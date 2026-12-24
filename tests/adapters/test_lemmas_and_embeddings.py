import openai
import pytest

from commerce_hub.adapters.embeddings import DIMENSIONS, GEMMA, OpenAIEmbedder
from commerce_hub.adapters.lemmas import UkrainianLemmatizer
from commerce_hub.errors import Refused, Unavailable
from tests.http_stub import HttpStub


@pytest.fixture(scope="module")
def lemmatizer() -> UkrainianLemmatizer:
    return UkrainianLemmatizer()


def test_forms_of_one_word_meet(lemmatizer: UkrainianLemmatizer) -> None:
    assert lemmatizer.lemmas("Двомісні намети") == lemmatizer.lemmas("двомісного намету")
    assert lemmatizer.lemmas("п'ять спальників") == lemmatizer.lemmas("п’ять спальники")


def test_words_that_say_nothing_are_left_out(lemmatizer: UkrainianLemmatizer) -> None:
    assert lemmatizer.lemmas("Намет до Львова та на зиму!") == ["намет", "львов", "зима"]
    assert lemmatizer.lemmas("... — ?!") == []


def test_codes_stay_as_they_are(lemmatizer: UkrainianLemmatizer) -> None:
    assert lemmatizer.lemmas("TENT-2-GR") == ["tent", "2", "gr"]


def vector(value: float, index: int) -> dict[str, object]:
    return {"object": "embedding", "index": index, "embedding": [value] * DIMENSIONS}


async def test_texts_and_queries_are_marked_and_the_order_is_kept(stub: HttpStub) -> None:
    usage = {"prompt_tokens": 1, "total_tokens": 1}
    stub.reply({"object": "list", "model": "m", "usage": usage,
                "data": [vector(2.0, 1), vector(1.0, 0)]})  # fmt: skip
    stub.reply({"object": "list", "model": "m", "usage": usage, "data": [vector(3.0, 0)]})
    async with openai.AsyncOpenAI(api_key="t", base_url=stub.url, max_retries=0) as client:
        embedder = OpenAIEmbedder(client, "m", GEMMA)
        documents = await embedder.documents(["Намет", "Рюкзак"])
        query = await embedder.query("палатка")
    assert [documents[0][0], documents[1][0], query[0]] == [1.0, 2.0, 3.0]
    assert stub.requests[0].json["input"][0] == "title: none | text: Намет"
    assert stub.requests[1].json["input"] == ["task: search result | query: палатка"]
    assert stub.requests[0].json["dimensions"] == DIMENSIONS


async def test_a_model_of_another_size_is_refused_before_the_database_is(stub: HttpStub) -> None:
    short = {"object": "embedding", "index": 0, "embedding": [0.1] * 1536}
    stub.reply({"object": "list", "model": "m", "data": [short],
                "usage": {"prompt_tokens": 1, "total_tokens": 1}})  # fmt: skip
    stub.reply({"error": {"message": "loading"}}, 503)
    async with openai.AsyncOpenAI(api_key="t", base_url=stub.url, max_retries=0) as client:
        embedder = OpenAIEmbedder(client, "m", GEMMA)
        with pytest.raises(Refused, match="768 numbers"):
            await embedder.query("палатка")
        with pytest.raises(Unavailable):
            await embedder.query("палатка")
