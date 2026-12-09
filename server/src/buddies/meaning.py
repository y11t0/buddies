"""Search by meaning: an embedding model puts each lesson and each query at a point, and near ones are alike.

The model is behind an OpenAI-compatible API, on the team's own machines or at
a provider. A server that was given none searches by words alone, and one that
was does the same for as long as its model does not answer.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from uuid import UUID

import httpx2
from fastmcp.utilities.logging import get_logger
from psycopg_pool import AsyncConnectionPool

from buddies.config import Settings
from buddies.store import vectors
from buddies.store.vectors import Vector

logger = get_logger(__name__)

# A search waits this many seconds for the model, and then goes by words alone.
QUERY_WAIT = 5
LESSON_WAIT = 60
# Lessons are placed when they are written. This often, in seconds, the server
# looks for one the model failed on or one that came back into circulation.
LOOK_AGAIN = 300
# What a model answers when it has too much to do just now.
BUSY = {429, 503}
# A text that any model takes.
A_WORD = "buddies"
# What can go wrong between asking the model and having a vector.
NO_VECTOR = (httpx2.HTTPError, LookupError, TypeError, ValueError)


class Meaning:
    def __init__(self, settings: Settings, pool: AsyncConnectionPool) -> None:
        self.model = settings.embeddings_model
        self._pool = pool
        self._written = asyncio.Event()
        self._refused: set[UUID] = set()
        self._api: httpx2.AsyncClient | None = None
        if settings.embeddings_url:
            self._url = f"{settings.embeddings_url.rstrip('/')}/embeddings"
            key = settings.embeddings_key
            self._api = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"} if key else None)

    async def of(self, query: str) -> Vector | None:
        """Where a query is; nothing on a server without a model, or when the model does not answer in time."""
        if self._api is None:
            return None
        try:
            return Vector(self.model, await self._embed(query, QUERY_WAIT))
        except NO_VECTOR as error:
            logger.warning("Searched by words alone, for want of the model's answer: %s", _why(error))
            return None

    def wrote(self) -> None:
        """Say that a lesson was written, so that the model places it."""
        self._written.set()

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Keep the lessons placed for as long as the block lasts."""
        if self._api is None:
            yield
            return
        keeping_up = asyncio.create_task(self._keep_up())
        try:
            yield
        finally:
            keeping_up.cancel()
            with suppress(asyncio.CancelledError):
                await keeping_up
            await self._api.aclose()

    async def _keep_up(self) -> None:
        try:
            size = len(await self._embed(A_WORD, LESSON_WAIT))
            logger.info("Search by meaning is on: %s gives vectors of %d numbers", self.model, size)
        except NO_VECTOR as error:
            logger.warning("Search goes by words alone until %s answers: %s", self._url, _why(error))
        while True:
            self._written.clear()
            try:
                await self._place_the_lacking()
            except Exception as error:  # whatever it is, the next round may fare better
                logger.warning("Some lessons are found by their words alone for now: %s", _why(error))
            with suppress(TimeoutError):
                await asyncio.wait_for(self._written.wait(), LOOK_AGAIN)

    async def _place_the_lacking(self) -> None:
        before = None
        while True:
            async with self._pool.connection() as conn:
                batch = await vectors.lacking(conn, self.model, before)
            if not batch:
                return
            for record_id, text in batch:
                if record_id in self._refused:
                    continue
                try:
                    vector = Vector(self.model, await self._embed(text, LESSON_WAIT))
                except httpx2.HTTPStatusError as error:
                    if error.response.status_code in BUSY:
                        raise
                    # Models refuse a text in ways of their own (llama.cpp one too long for it with a 500), and a
                    # broken one answers the same to everything. If it still places a word, it is the lesson.
                    await self._embed(A_WORD, LESSON_WAIT)
                    logger.warning("The model will not take lesson %s: %s", record_id, _why(error))
                    self._refused.add(record_id)  # not asked again until the server starts again
                    continue
                async with self._pool.connection() as conn:
                    await vectors.keep(conn, record_id, vector)
            before = batch[-1][0]

    async def _embed(self, text: str, wait: float) -> list[float]:
        answer = await self._api.post(self._url, json={"model": self.model, "input": text}, timeout=wait)
        answer.raise_for_status()
        return [float(number) for number in answer.json()["data"][0]["embedding"]]


def _why(error: Exception) -> str:
    if isinstance(error, httpx2.HTTPStatusError):
        return f"{error.response.status_code} {error.response.text[:200]}"
    return f"{type(error).__name__} {error}".strip()
