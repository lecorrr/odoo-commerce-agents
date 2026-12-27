from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import anthropic
import pytest

from commerce_hub.adapters.llm.claude import ClaudeModel
from commerce_hub.adapters.llm.prices import FREE, prices_for
from commerce_hub.contracts import Author
from commerce_hub.core.toolbox import TOOLS, description, schema
from commerce_hub.errors import Refused, Unavailable
from commerce_hub.ports import Stop, ToolResult, ToolSpec, Utterance
from tests.http_stub import HttpStub

HISTORY = [
    Utterance(Author.CUSTOMER, "Вітаю"),
    Utterance(Author.ASSISTANT, "Вітаю!"),
    Utterance(Author.CUSTOMER, "Є намет?"),
]
SPECS = [
    ToolSpec(name, description(TOOLS[name]), schema(TOOLS[name]))
    for name in ("search_products", "handoff_to_operator")
]
THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}
CALL = {
    "type": "tool_use", "id": "toolu_1", "name": "search_products",
    "input": {"query": "намет", "max_price": None},
}  # fmt: skip


def answer(content: list[Any], stop: str = "end_turn", **usage: int) -> dict[str, Any]:
    counts = {"input_tokens": 100, "output_tokens": 20, **usage}
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
        "content": content, "stop_reason": stop, "stop_sequence": None, "usage": counts,
    }  # fmt: skip


def text(words: str) -> dict[str, str]:
    return {"type": "text", "text": words}


@pytest.fixture
async def client(stub: HttpStub) -> AsyncIterator[anthropic.AsyncAnthropic]:
    async with anthropic.AsyncAnthropic(
        api_key="test", base_url=stub.url, max_retries=0
    ) as connection:
        yield connection


@pytest.fixture
def model(client: anthropic.AsyncAnthropic) -> ClaudeModel:
    return ClaudeModel(client, "claude-opus-5-6", prices_for("claude-opus-5-6", ""))


async def test_a_tool_is_called_and_everything_goes_back_unchanged(
    stub: HttpStub, model: ClaudeModel
) -> None:
    second = {**CALL, "id": "toolu_2"}
    stub.reply(answer([THINKING, CALL, second], "tool_use", cache_read_input_tokens=900))
    stub.reply(answer([text("Є за 4200 грн.")]))
    dialogue = model.start("Ти помічник", HISTORY, SPECS)
    first = await dialogue.next()
    assert first.stop is Stop.WANTS_TOOLS
    assert [(call.id, call.arguments) for call in first.calls] == [
        ("toolu_1", {"query": "намет", "max_price": None}),
        ("toolu_2", {"query": "намет", "max_price": None}),
    ]
    results = [ToolResult("toolu_1", '{"products": []}'), ToolResult("toolu_2", "no", True)]
    final = await dialogue.next(results)
    assert (final.stop, final.text) == (Stop.ANSWERED, "Є за 4200 грн.")

    opening, following = (request.json for request in stub.requests)
    assert opening["messages"] == [
        {"role": "user", "content": "Вітаю"},
        {"role": "assistant", "content": "Вітаю!"},
        {"role": "user", "content": "Є намет?"},
    ]
    assert opening["output_config"] == {"effort": "low"}
    assert opening["cache_control"] == {"type": "ephemeral"}
    assert opening["system"] == [
        {"type": "text", "text": "Ти помічник", "cache_control": {"type": "ephemeral"}}
    ]
    assert opening["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in stub.requests[0].headers["anthropic-beta"]
    assert all(tool["strict"] for tool in opening["tools"])
    assert not {"temperature", "top_p", "tool_choice", "thinking"} & set(opening)
    assert following["messages"][:3] == opening["messages"]
    assert following["messages"][3] == {"role": "assistant", "content": [THINKING, CALL, second]}
    assert following["messages"][4]["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": '{"products": []}',
         "is_error": False},
        {"type": "tool_result", "tool_use_id": "toolu_2", "content": "no", "is_error": True},
    ]  # fmt: skip


async def test_tokens_are_counted_and_priced(stub: HttpStub, model: ClaudeModel) -> None:
    reads, writes = 1000, 200
    stub.reply(
        answer([text("Так.")], cache_read_input_tokens=reads, cache_creation_input_tokens=writes)
    )
    reply = await model.start("", HISTORY, []).next()
    assert (reply.usage.input_tokens, reply.usage.cached_tokens) == (1300, 1000)
    # 100 fresh at $4, 1000 cached at $0.20, 200 written at $5 and 20 of output at $20 per million
    assert reply.usage.cost_usd == Decimal("0.0020")


def test_haiku_costs_five_times_as_much_from_100_000_tokens_on() -> None:
    haiku = prices_for("claude-haiku-5-5", "")
    # 1000 fresh at $0.10, 99,000 cached at $0.01 and 500 of output at $0.50 per million
    assert haiku.cost(1000, 99_000, 0, 500) == Decimal("0.0013400")
    assert haiku.cost(1001, 99_000, 0, 500) == Decimal("0.0013401") * 5


async def test_output_that_broke_its_schema_is_thrown_away_and_asked_for_again(
    stub: HttpStub, model: ClaudeModel
) -> None:
    stub.reply(answer([{**CALL, "input": {"query": "на"}}], "schema_enforcement_failed"))
    stub.reply(answer([CALL], "tool_use"))
    reply = await model.start("", HISTORY, SPECS).next()
    assert reply.stop is Stop.WANTS_TOOLS
    assert reply.usage.output_tokens == 40, "both answers were paid for"
    assert stub.requests[1].json["messages"] == stub.requests[0].json["messages"]


@pytest.mark.parametrize(
    ("stop_reason", "expected"),
    [
        ("refusal", Stop.REFUSED),
        ("max_tokens", Stop.CUT),
        ("model_context_window_exceeded", Stop.CUT),
        ("something_new", Stop.CUT),
    ],
)
async def test_a_call_in_an_unfinished_answer_is_never_run(
    stub: HttpStub, model: ClaudeModel, stop_reason: str, expected: Stop
) -> None:
    stub.reply(answer([CALL], stop_reason))
    reply = await model.start("", HISTORY, SPECS).next()
    assert (reply.stop, reply.calls, reply.text) == (expected, (), "")


async def test_after_a_fallback_the_first_model_leaves_no_traces(
    stub: HttpStub, model: ClaudeModel
) -> None:
    switch = {
        "type": "fallback",
        "from": {"model": "claude-opus-5-6"},
        "to": {"model": "claude-opus-4-8"},
    }
    begun = [THINKING, text("Зараз подивлюсь."), {**CALL, "id": "toolu_0"}]
    stub.reply(answer([*begun, switch, CALL], "tool_use"))
    stub.reply(answer([text("Є.")]))
    dialogue = model.start("", HISTORY, SPECS)
    reply = await dialogue.next()
    assert [call.id for call in reply.calls] == ["toolu_1"], "what it had begun is not run either"
    await dialogue.next([ToolResult("toolu_1", "{}")])
    sent_back = stub.requests[1].json["messages"][3]["content"]
    assert [block["type"] for block in sent_back] == ["text", "fallback", "tool_use"]
    assert sent_back[-1]["id"] == "toolu_1"


@pytest.mark.parametrize("nothing", [[], [THINKING]])
async def test_an_empty_answer_stays_out_of_the_conversation(
    stub: HttpStub, model: ClaudeModel, nothing: list[Any]
) -> None:
    stub.reply(answer(nothing))
    stub.reply(answer([text("Є.")]))
    dialogue = model.start("", HISTORY, SPECS)
    assert (await dialogue.next()).text == ""
    assert (await dialogue.next(note="Напиши відповідь.")).text == "Є."
    assert stub.requests[1].json["messages"][len(HISTORY) :] == [
        {"role": "user", "content": [{"type": "text", "text": "Напиши відповідь."}]}
    ]


async def test_the_smallest_model_is_asked_without_a_fallback(
    stub: HttpStub, client: anthropic.AsyncAnthropic
) -> None:
    """For it the API answers a list of fallbacks with an error."""
    stub.reply(answer([text("Так.")]))
    await ClaudeModel(client, "claude-haiku-5-5", FREE).start("", HISTORY, []).next()
    assert "fallbacks" not in stub.requests[0].json


@pytest.mark.parametrize(("status", "wait"), [(429, "7"), (529, ""), (500, "")])
async def test_trouble_that_passes(
    stub: HttpStub, model: ClaudeModel, status: int, wait: str
) -> None:
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
    stub.reply(error, status, retry_after=wait)
    with pytest.raises(Unavailable, match="Claude") as caught:
        await model.start("", HISTORY, []).next()
    assert caught.value.retry_after == (7.0 if wait else None)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, {"type": "authentication_error", "message": "bad key"}),
        (
            429,
            {
                "type": "rate_limit_error",
                "message": "no money",
                "details": {"error_code": "enforced_spend_limit_reached"},
            },
        ),
    ],
)
async def test_trouble_that_stays(
    stub: HttpStub, model: ClaudeModel, status: int, error: dict[str, Any]
) -> None:
    stub.reply({"type": "error", "error": error}, status)
    with pytest.raises(Refused, match=f"{status}.*{error['message']}"):
        await model.start("", HISTORY, []).next()


async def test_no_connection_is_trouble_that_passes() -> None:
    client = anthropic.AsyncAnthropic(api_key="t", base_url="http://127.0.0.1:9", max_retries=0)
    with pytest.raises(Unavailable, match="APIConnectionError"):
        await ClaudeModel(client, "claude-opus-5-6", FREE).start("", HISTORY, []).next()
    await client.close()


async def test_a_sign_in_that_has_run_out_is_trouble_that_stays() -> None:
    def renewed(*, force_refresh: bool = False) -> anthropic.AccessToken:
        raise anthropic.WorkloadIdentityError("re-run `ant auth login`")

    async with anthropic.AsyncAnthropic(
        credentials=renewed, base_url="http://127.0.0.1:9"
    ) as client:
        model = ClaudeModel(client, "claude-opus-5-6", FREE)
        with pytest.raises(Refused, match="re-run `ant auth login`"):
            await model.check()
