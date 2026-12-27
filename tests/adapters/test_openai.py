import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import openai
import pytest

from commerce_hub.adapters.llm.openai_responses import OpenAIModel
from commerce_hub.adapters.llm.prices import prices_for
from commerce_hub.contracts import Author
from commerce_hub.core.toolbox import TOOLS, description, schema
from commerce_hub.errors import ConfigError, Refused, Unavailable
from commerce_hub.ports import Stop, ToolResult, ToolSpec, Utterance
from tests.http_stub import HttpStub

HISTORY = [Utterance(Author.CUSTOMER, "Є намет?")]
TOOL = TOOLS["search_products"]
SPECS = [ToolSpec("search_products", description(TOOL), schema(TOOL))]
REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "abc"}


def call(arguments: str) -> dict[str, Any]:
    return {
        "type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "search_products",
        "arguments": arguments, "status": "completed",
    }  # fmt: skip


def message(part: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "message", "id": "m_1", "role": "assistant", "status": "completed",
        "content": [part],
    }  # fmt: skip


def words(text: str) -> dict[str, Any]:
    return message({"type": "output_text", "text": text, "annotations": []})


def spent(**details: int) -> dict[str, Any]:
    used = {"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050}
    return {**answer([words("Так.")]), "usage": {**used, "input_tokens_details": details}}


def answer(output: list[Any], status: str = "completed", reason: str = "") -> dict[str, Any]:
    return {
        "id": "resp_1", "object": "response", "created_at": 1, "status": status, "model": "m",
        "output": output, "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "incomplete_details": {"reason": reason} if reason else None,
        "usage": {
            "input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050,
            "input_tokens_details": {"cached_tokens": 800, "cache_write_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }  # fmt: skip


@pytest.fixture
async def model(stub: HttpStub) -> AsyncIterator[OpenAIModel]:
    prices = prices_for("some-model", "1/0.1/1.25/4")
    async with openai.AsyncOpenAI(api_key="test", base_url=stub.url, max_retries=0) as client:
        yield OpenAIModel(client, "some-model", prices)


async def test_a_tool_is_called_and_the_reasoning_goes_back(
    stub: HttpStub, model: OpenAIModel
) -> None:
    asked = call(json.dumps({"query": "намет", "max_price": None}))
    stub.reply(answer([REASONING, asked]))
    stub.reply(answer([words("Є за 4200 грн.")]))
    dialogue = model.start("Ти помічник", HISTORY, SPECS)
    first = await dialogue.next()
    assert first.stop is Stop.WANTS_TOOLS
    assert first.calls[0].arguments == {"query": "намет", "max_price": None}
    assert (first.usage.input_tokens, first.usage.cached_tokens) == (1000, 800)
    # 200 fresh at $1, 800 cached at $0.10 and 50 of output at $4 per million
    assert first.usage.cost_usd == Decimal("0.00048")
    final = await dialogue.next([ToolResult("call_1", "no such thing", True)], note="Перевір")
    assert (final.stop, final.text) == (Stop.ANSWERED, "Є за 4200 грн.")

    opening, following = (request.json for request in stub.requests)
    assert (opening["store"], opening["instructions"]) == (False, "Ти помічник")
    assert opening["tools"][0]["strict"] is True
    kinds = [item.get("type", item.get("role")) for item in following["input"]]
    assert kinds == ["user", "reasoning", "function_call", "function_call_output", "user"]
    assert following["input"][1]["encrypted_content"] == "abc"
    assert following["input"][3]["output"] == "ERROR: no such thing"


@pytest.mark.parametrize("nothing", [[], [REASONING]])
async def test_an_empty_answer_stays_out_of_the_conversation(
    stub: HttpStub, model: OpenAIModel, nothing: list[Any]
) -> None:
    stub.reply(answer(nothing))
    stub.reply(answer([words("Є.")]))
    dialogue = model.start("", [Utterance(Author.CUSTOMER, "Є намет?")], SPECS)
    assert (await dialogue.next()).text == ""
    assert (await dialogue.next(note="Напиши відповідь.")).text == "Є."
    assert [item["content"] for item in stub.requests[1].json["input"]] == [
        "Є намет?",
        "Напиши відповідь.",
    ]


@pytest.mark.parametrize(
    ("details", "cost"),
    [
        # 100 fresh at $1, 800 from the cache at $0.10, 100 into it at $1.25, 50 of output at $4
        ({"cached_tokens": 800, "cache_write_tokens": 100}, "0.000505"),
        ({"cached_tokens": 800}, "0.00048"),  # as Ollama counts them
    ],
)
async def test_what_goes_into_the_cache_is_paid_for(
    stub: HttpStub, model: OpenAIModel, details: dict[str, int], cost: str
) -> None:
    stub.reply(spent(**details))
    assert (await model.start("", HISTORY, []).next()).usage.cost_usd == Decimal(cost)


async def test_notes_on_its_own_work_are_not_the_answer(stub: HttpStub, model: OpenAIModel) -> None:
    note = {**words("Спершу пошукаю намет."), "phase": "commentary"}
    stub.reply(answer([note, {**words("Є за 4200 грн."), "phase": "final_answer"}]))
    assert (await model.start("", HISTORY, []).next()).text == "Є за 4200 грн."


@pytest.mark.parametrize("arguments", ["{broken", '["a list"]'])
async def test_arguments_that_are_not_an_object(
    stub: HttpStub, model: OpenAIModel, arguments: str
) -> None:
    stub.reply(answer([call(arguments)]))
    reply = await model.start("", HISTORY, SPECS).next()
    assert reply.calls[0].arguments is None


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (answer([], "incomplete", "max_output_tokens"), Stop.CUT),
        (answer([], "incomplete", "content_filter"), Stop.REFUSED),
        (answer([message({"type": "refusal", "refusal": "Ні"})]), Stop.REFUSED),
    ],
)
async def test_an_answer_that_cannot_be_used(
    stub: HttpStub, model: OpenAIModel, response: dict[str, Any], expected: Stop
) -> None:
    stub.reply(response)
    assert (await model.start("", HISTORY, SPECS).next()).stop is expected


async def test_errors_are_told_apart(stub: HttpStub, model: OpenAIModel) -> None:
    stub.reply({"error": {"message": "slow down"}}, 429, retry_after="3")
    with pytest.raises(Unavailable, match=r"429.*slow down") as caught:
        await model.start("", HISTORY, []).next()
    assert caught.value.retry_after == 3
    stub.reply({"error": {"message": "no money", "code": "insufficient_quota"}}, 429)
    with pytest.raises(Refused, match="no money"):
        await model.start("", HISTORY, []).next()
    stub.reply({"error": {"message": "no such model"}}, 404)
    with pytest.raises(Refused, match="404"):
        await model.start("", HISTORY, []).next()
    stub.reply(answer([], "failed"))
    with pytest.raises(Unavailable, match="failed"):
        await model.start("", HISTORY, []).next()


@pytest.mark.parametrize("given", ["", "1/2/3", "a/b/c/d"])
def test_a_model_without_prices_does_not_start(given: str) -> None:
    with pytest.raises(ConfigError, match="LLM_PRICES"):
        prices_for("some-model", given)
