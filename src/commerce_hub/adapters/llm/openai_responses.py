"""OpenAI's Responses API through the official SDK. Ollama speaks it too, so a local model needs
only another address.
"""

import json
import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import openai
from openai.types.responses import FunctionToolParam, Response

from commerce_hub.adapters.llm.prices import Prices
from commerce_hub.contracts import Author
from commerce_hub.errors import Refused, Unavailable
from commerce_hub.ports import ModelReply, Stop, ToolCall, ToolResult, ToolSpec, Usage, Utterance

log = logging.getLogger(__name__)


class OpenAIModel:
    def __init__(
        self,
        client: openai.AsyncOpenAI,
        model: str,
        prices: Prices,
        *,
        effort: str = "low",
        max_tokens: int = 4000,
    ) -> None:
        self._client = client
        self._model = model
        self._prices = prices
        self._options: dict[str, Any] = {
            "model": model,
            "max_output_tokens": max_tokens,
            "reasoning": {"effort": effort},
            # Nothing is kept at the provider. The reasoning travels with us, encrypted.
            "store": False,
            "include": ["reasoning.encrypted_content"],
        }

    @property
    def name(self) -> str:
        return self._model

    def start(
        self, system: str, history: Sequence[Utterance], tools: Sequence[ToolSpec]
    ) -> "OpenAIDialogue":
        return OpenAIDialogue(self, system, history, tools)

    async def check(self) -> None:
        """Raise unless the key is good and the model exists. It costs nothing."""
        with _our_errors():
            await self._client.models.retrieve(self._model)

    async def ask(self, system: str, items: list[Any], tools: list[FunctionToolParam]) -> Response:
        with _our_errors():
            response: Response = await self._client.responses.create(
                instructions=system, input=items, tools=tools, **self._options
            )
        return response

    def usage(self, response: Response) -> Usage:
        if response.usage is None:
            return Usage()
        details = response.usage.input_tokens_details
        cached = details.cached_tokens or 0
        written = details.cache_write_tokens or 0  # servers that copy the API leave it out
        output = response.usage.output_tokens
        fresh = response.usage.input_tokens - cached - written
        return Usage(
            input_tokens=response.usage.input_tokens,
            cached_tokens=cached,
            output_tokens=output,
            cost_usd=self._prices.cost(fresh, cached, written, output),
        )


class OpenAIDialogue:
    def __init__(
        self,
        model: OpenAIModel,
        system: str,
        history: Sequence[Utterance],
        tools: Sequence[ToolSpec],
    ) -> None:
        self._model = model
        self._system = system
        self._items: list[Any] = [
            {
                "role": "user" if said.author is Author.CUSTOMER else "assistant",
                "content": said.text,
            }
            for said in history
        ]
        self._tools: list[FunctionToolParam] = [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.schema,
                "strict": True,
            }
            for tool in tools
        ]

    async def next(self, results: Sequence[ToolResult] = (), note: str = "") -> ModelReply:
        self._items += [
            {
                "type": "function_call_output",
                "call_id": result.call_id,
                "output": f"ERROR: {result.content}" if result.is_error else result.content,
            }
            for result in results
        ]
        if note:
            self._items.append({"role": "user", "content": note})
        response = await self._model.ask(self._system, self._items, self._tools)
        usage = self._model.usage(response)
        if response.status == "incomplete":
            reason = response.incomplete_details.reason if response.incomplete_details else None
            log.warning("the answer is incomplete: %s", reason)
            stop = Stop.REFUSED if reason == "content_filter" else Stop.CUT
            return ModelReply(stop, usage=usage)
        if response.status != "completed":
            raise Unavailable(f"OpenAI: the response is {response.status}")
        reply = _reply(response, usage)
        # Reasoning items have to come back together with what followed from them, or not at all.
        if reply.text or reply.calls:
            self._items += [item.model_dump(exclude_none=True) for item in response.output]
        return reply


def _reply(response: Response, usage: Usage) -> ModelReply:
    texts = []
    calls = []
    for item in response.output:
        if item.type == "function_call":
            calls.append(ToolCall(item.call_id, item.name, _arguments(item.arguments)))
        elif item.type == "message" and item.phase != "commentary":  # notes on its own work
            for part in item.content:
                if part.type == "refusal":
                    return ModelReply(Stop.REFUSED, usage=usage)
                texts.append(part.text)
    stop = Stop.WANTS_TOOLS if calls else Stop.ANSWERED
    return ModelReply(stop, "\n".join(texts), tuple(calls), usage)


def _arguments(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


@contextmanager
def _our_errors() -> Iterator[None]:
    try:
        yield
    except (openai.APIConnectionError, openai.InternalServerError) as error:
        raise Unavailable(f"OpenAI: {type(error).__name__}") from error
    except openai.APIStatusError as error:
        said = f"OpenAI: {error.message}"
        # An account without money answers 429 too, and waiting does not fill it.
        if error.status_code in {408, 409, 429} and error.code != "insufficient_quota":
            raise Unavailable(said, _seconds(error.response.headers)) from error
        raise Refused(said) from error


def _seconds(headers: Any) -> float | None:
    try:
        return float(headers.get("retry-after", ""))
    except ValueError:
        return None
