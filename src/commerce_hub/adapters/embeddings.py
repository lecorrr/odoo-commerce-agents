"""Embeddings over the API that OpenAI made and local servers copy."""

from collections.abc import Sequence
from dataclasses import dataclass

import openai

from commerce_hub.errors import Refused, Unavailable

DIMENSIONS = 768  # the size of the columns in the database


@dataclass(frozen=True, slots=True)
class Prefixes:
    """Some models were trained to see what a text is for."""

    document: str = ""
    query: str = ""


# From the model card of EmbeddingGemma.
GEMMA = Prefixes(document="title: none | text: ", query="task: search result | query: ")


class OpenAIEmbedder:
    def __init__(self, client: openai.AsyncOpenAI, model: str, prefixes: Prefixes) -> None:
        self._client = client
        self._model = model
        self._prefixes = prefixes

    @property
    def name(self) -> str:
        return self._model

    async def documents(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._embed([self._prefixes.document + text for text in texts])

    async def query(self, text: str) -> list[float]:
        return (await self._embed([self._prefixes.query + text]))[0]

    async def check(self) -> None:
        """Raise unless the model answers with vectors of the right size."""
        await self.query("намет")

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = await self._client.embeddings.create(
                model=self._model, input=texts, dimensions=DIMENSIONS, encoding_format="float"
            )
        except (openai.APIConnectionError, openai.InternalServerError) as error:
            raise Unavailable(f"embeddings: {type(error).__name__}") from error
        except openai.APIStatusError as error:
            if error.status_code in {408, 409, 429}:
                raise Unavailable(f"embeddings: {error.status_code}") from error
            raise Refused(f"embeddings: {error.status_code} {error.message}") from error
        vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
        if len(vectors) != len(texts) or any(len(vector) != DIMENSIONS for vector in vectors):
            raise Refused(f"embeddings: {self._model} did not return {DIMENSIONS} numbers per text")
        return vectors
