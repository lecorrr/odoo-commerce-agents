"""Claude through the official SDK."""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import anthropic
from anthropic.types.beta import BetaMessage, BetaTextBlockParam, BetaToolParam, BetaUsage

from commerce_hub.adapters.llm.prices import Prices
from commerce_hub.contracts import Author
from commerce_hub.errors import Refused, Unavailable
from commerce_hub.ports import ModelReply, Stop, ToolCall, ToolResult, ToolSpec, Usage, Utterance

log = logging.getLogger(__name__)

# When the safety classifiers decline a request, the API asks another model within the same call.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_WITHOUT_FALLBACK = ("claude-haiku",)


class ClaudeModel:
    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        model: str,
        prices: Prices,
        *,
        effort: str = "low",
        max_tokens: int = 8000,
    ) -> None:
        self._client = client
        self._model = model
        self._prices = prices
        self._options: dict[str, Any] = {
            "model": model,
            # Thinking is part of the output, so there must be room for more than the reply.
            "max_tokens": max_tokens,
            "output_config": {"effort": effort},
            "cache_control": {"type": "ephemeral"},
        }
        if not model.startswith(_WITHOUT_FALLBACK):
            self._options |= {"betas": [_FALLBACK_BETA], "fallbacks": "default"}

    @property
    def name(self) -> str:
        return self._model

    def start(
        self, system: str, history: Sequence[Utterance], tools: Sequence[ToolSpec]
    ) -> "ClaudeDialogue":
        return ClaudeDialogue(self, system, history, tools)

    async def check(self) -> None:
        """Raise unless the key is good and the model exists. It costs nothing."""
        with _our_errors():
            await self._client.models.retrieve(self._model)

    async def ask(
        self, system: str, messages: list[Any], tools: list[BetaToolParam]
    ) -> BetaMessage:
        # Two marks for the cache. This one keeps the prompt and the tools for every conversation,
        # the one in the options follows the end of this conversation from step to step.
        prompt: list[BetaTextBlockParam] = [
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
        ]
        with _our_errors():
            response: BetaMessage = await self._client.beta.messages.create(
                system=prompt, messages=messages, tools=tools, **self._options
            )
        return response

    def usage(self, usage: BetaUsage) -> Usage:
        cached = usage.cache_read_input_tokens or 0
        written = usage.cache_creation_input_tokens or 0
        return Usage(
            input_tokens=usage.input_tokens + cached + written,
            cached_tokens=cached,
            output_tokens=usage.output_tokens,
            cost_usd=self._prices.cost(usage.input_tokens, cached, written, usage.output_tokens),
        )


class ClaudeDialogue:
    """The history is only ever added to: the API checks that thinking blocks come back in the
    conversation that produced them, and the cache works from the start of the request.
    """

    def __init__(
        self,
        model: ClaudeModel,
        system: str,
        history: Sequence[Utterance],
        tools: Sequence[ToolSpec],
    ) -> None:
        self._model = model
        self._system = system
        self._messages: list[Any] = [
            {
                "role": "user" if said.author is Author.CUSTOMER else "assistant",
                "content": said.text,
            }
            for said in history
        ]
        self._tools: list[BetaToolParam] = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.schema,
                "strict": True,
            }
            for tool in tools
        ]

    async def next(self, results: Sequence[ToolResult] = (), note: str = "") -> ModelReply:
        if content := _tool_results(results, note):
            self._messages.append({"role": "user", "content": content})
        response, usage = await self._ask()
        # As text, because the SDK's list of reasons is older than the API's.
        stop = str(response.stop_reason)
        if stop == "refusal":
            return ModelReply(Stop.REFUSED, usage=usage)
        if stop not in {"end_turn", "stop_sequence", "tool_use"}:
            log.warning("claude stopped with %s", stop)
            return ModelReply(Stop.CUT, usage=usage)
        answer = _what_counts(response)
        text = "\n".join(block.text for block in answer if block.type == "text")
        calls = tuple(
            ToolCall(block.id, block.name, dict(block.input))
            for block in answer
            if block.type == "tool_use"
        )
        # An empty answer has no place in the history, and the API's documentation says so too.
        if text or calls:
            self._messages.append({"role": "assistant", "content": answer})
        if stop != "tool_use":
            return ModelReply(Stop.ANSWERED, text, usage=usage)
        return ModelReply(Stop.WANTS_TOOLS, text, calls, usage)

    async def _ask(self) -> tuple[BetaMessage, Usage]:
        """Output that never matched a schema is thrown away, and asking again can help."""
        response = await self._model.ask(self._system, self._messages, self._tools)
        usage = self._model.usage(response.usage)
        if str(response.stop_reason) == "schema_enforcement_failed":
            response = await self._model.ask(self._system, self._messages, self._tools)
            usage += self._model.usage(response.usage)
        return response, usage


def _tool_results(results: Sequence[ToolResult], note: str) -> list[dict[str, Any]]:
    """All results of one step go back in one message, or the model unlearns to call in parallel."""
    content: list[dict[str, Any]] = [
        {
            "type": "tool_result",
            "tool_use_id": result.call_id,
            "content": result.content,
            "is_error": result.is_error,
        }
        for result in results
    ]
    if note:
        content.append({"type": "text", "text": note})
    return content


def _what_counts(response: BetaMessage) -> list[Any]:
    """The answer unchanged, except after a fallback: the calls and thoughts that the first model
    began before it was stopped do not belong to the answer any more.
    """
    switches = [place for place, block in enumerate(response.content) if block.type == "fallback"]
    if not switches:
        return list(response.content)
    last = switches[-1]
    return [
        block
        for place, block in enumerate(response.content)
        if place >= last or block.type in {"text", "fallback"}
    ]


@contextmanager
def _our_errors() -> Iterator[None]:
    try:
        yield
    except (anthropic.APIConnectionError, anthropic.InternalServerError) as error:
        raise Unavailable(f"Claude: {type(error).__name__}") from error
    except anthropic.APIStatusError as error:
        said = f"Claude: {error.message}"
        # An account at its limit of spending answers 429 too, and waiting does not raise it.
        spent = error.error_code == "enforced_spend_limit_reached"
        if error.status_code in {408, 409, 429, 529} and not spent:
            raise Unavailable(said, _seconds(error.response.headers)) from error
        raise Refused(said) from error
    except anthropic.AnthropicError as error:
        # The sign-in of `ant auth login` has run out, or its file is broken.
        raise Refused(f"Claude: {error}") from error


def _seconds(headers: Any) -> float | None:
    try:
        return float(headers.get("retry-after", ""))
    except ValueError:
        return None
