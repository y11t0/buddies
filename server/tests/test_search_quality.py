import os
import time
from uuid import UUID

import pytest
from psycopg import AsyncConnection

from buddies.core.models import Kind, Member, NewRecord
from buddies.core.search import searchable
from buddies.store import limits, members, records, vectors
from conftest import call_on, server
from search_cases import (
    ENGLISH_FOR_TURKISH,
    LESSONS,
    PARAPHRASES,
    QUERIES,
    SUPERSEDES,
    TURKISH_FOR_ENGLISH,
    TURKISH_FOR_TURKISH,
    TURKISH_LESSONS,
)

pytestmark = pytest.mark.anyio

# Measured when the ranking was chosen: 41 of 43. The two misses are a query that
# shares no word with its lesson and one where a second lesson fits as well.
REQUIRED_FIRST = 40

# Search matches words, so a query that describes a problem in words of its own,
# or in another language than the lesson, mostly finds nothing. Measured on
# 2026-12-09 as the right lesson first, and among the first three, out of each
# set: 4 and 7 of 32, 3 and 3 of 16, 16 and 16 of 18, 7 and 8 of 10. English
# queries find Turkish lessons through the names from the code. The floors are
# one below; a search by meaning has these numbers to beat.
OTHER_WORDS = [
    pytest.param(PARAPHRASES, 3, 6, id="in other words"),
    pytest.param(TURKISH_FOR_ENGLISH, 2, 2, id="Turkish for an English lesson"),
    pytest.param(TURKISH_FOR_TURKISH, 15, 15, id="Turkish for a Turkish lesson"),
    pytest.param(ENGLISH_FOR_TURKISH, 6, 7, id="English for a Turkish lesson"),
]

# With an embedding model, the lessons that have every word of a query come
# first and the rest follow by meaning. Measured on 2026-12-09 by the test
# below, with BAAI/bge-m3 in 16-bit floats behind llama.cpp's server: the right
# lesson first, and among the first three, was 42 and 43 of 43, 15 and 24 of 32,
# 13 and 14 of 16, 18 and 18 of 18, 10 and 10 of 10. The floors are one below.
# No model comes with the tests: this one runs when BUDDIES_TEST_EMBEDDINGS_URL
# and BUDDIES_TEST_EMBEDDINGS_MODEL name one.
MODEL = {
    "embeddings_url": os.environ.get("BUDDIES_TEST_EMBEDDINGS_URL"),
    "embeddings_model": os.environ.get("BUDDIES_TEST_EMBEDDINGS_MODEL"),
}
BY_MEANING = {
    "the lesson's own words": (QUERIES, 41, 42),
    "in other words": (PARAPHRASES, 14, 23),
    "Turkish for an English lesson": (TURKISH_FOR_ENGLISH, 12, 13),
    "Turkish for a Turkish lesson": (TURKISH_FOR_TURKISH, 17, 17),
    "English for a Turkish lesson": (ENGLISH_FOR_TURKISH, 9, 9),
}

type Lessons = list[tuple[str, str, str, str]]
type Queries = list[tuple[str, str, str]]


async def test_the_right_lesson_comes_first_for_nearly_every_query(
    conn: AsyncConnection, ada: Member, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _ = await _found(conn, ada, monkeypatch, LESSONS, QUERIES)
    assert first >= REQUIRED_FIRST


@pytest.mark.parametrize(("queries", "required_first", "required_among_three"), OTHER_WORDS)
async def test_what_is_found_when_a_query_does_not_repeat_the_lesson(
    conn: AsyncConnection,
    ada: Member,
    monkeypatch: pytest.MonkeyPatch,
    queries: Queries,
    required_first: int,
    required_among_three: int,
) -> None:
    first, among_three = await _found(conn, ada, monkeypatch, [*LESSONS, *TURKISH_LESSONS], queries)
    assert (first >= required_first, among_three >= required_among_three) == (True, True), (first, among_three)


@pytest.mark.skipif(not all(MODEL.values()), reason="no embedding model was named to measure with")
async def test_what_is_found_with_an_embedding_model(
    conn: AsyncConnection, ada: Member, monkeypatch: pytest.MonkeyPatch, database_url: str
) -> None:
    ids = await _remembered(conn, ada, monkeypatch, [*LESSONS, *TURKISH_LESSONS])
    as_ada = {"Authorization": f"Bearer {await members.issue(conn, ada)}"}
    await vectors.prepare(conn, MODEL["embeddings_model"])
    await conn.commit()

    measured = {}
    with server(database_url, **MODEL) as http:
        patience = time.monotonic() + 600
        while (await (await conn.execute("select count(*) from record_vectors")).fetchone())[0] < len(ids):
            assert time.monotonic() < patience, "the model did not place the lessons in ten minutes"
            await conn.commit()
            time.sleep(0.5)
        for name, (queries, _, _) in BY_MEANING.items():
            places = []
            for query, repo, expected in queries:
                result = call_on(http, as_ada, "search", repo=repo, query=query, limit=3)["structuredContent"]["result"]
                places.append(_place(ids[expected], [UUID(each["id"]) for each in result]))
            measured[name] = _counted(places)

    print(measured)  # `pytest -rP` shows it, to whoever measures a model of their own
    required = {name: (first, among_three) for name, (_, first, among_three) in BY_MEANING.items()}
    short = {name: got for name, got in measured.items() if got[0] < required[name][0] or got[1] < required[name][1]}
    assert not short, (measured, required)


async def _found(
    conn: AsyncConnection, ada: Member, monkeypatch: pytest.MonkeyPatch, lessons: Lessons, queries: Queries
) -> tuple[int, int]:
    """For how many of the queries the right lesson comes first, and for how many among the first three."""
    ids = await _remembered(conn, ada, monkeypatch, lessons)
    places = []
    for query, repo, expected in queries:
        found = await records.search(conn, ada, repo, query, limit=3)
        places.append(_place(ids[expected], [record.id for record in found]))
    return _counted(places)


async def _remembered(
    conn: AsyncConnection, ada: Member, monkeypatch: pytest.MonkeyPatch, lessons: Lessons
) -> dict[str, UUID]:
    """Record the lessons, a replacement after the lesson it replaces, and return their ids."""
    monkeypatch.setitem(limits.HOURLY, "records", ("author_id", "created_at", len(lessons)))
    ids = {}
    for key, repo, summary, detail in sorted(lessons, key=lambda lesson: lesson[0] in SUPERSEDES):
        lesson = NewRecord(kind=Kind.PITFALL, summary=summary, detail=detail, supersedes=ids.get(SUPERSEDES.get(key)))
        ids[key] = (await records.remember(conn, ada, repo, lesson)).id
    return ids


def _place(expected: UUID, found: list[UUID]) -> int | None:
    return found.index(expected) if expected in found else None


def _counted(places: list[int | None]) -> tuple[int, int]:
    return places.count(0), len(places) - places.count(None)


@pytest.mark.parametrize(
    ("text", "added"),
    [
        ("see src/api/stripeHandler.ts", "src api stripeHandler stripe Handler ts"),
        ("call getUserById", "getUserById get User By Id"),
        ("an HTTPServer and a userID", "HTTPServer HTTP Server userID user ID"),
        ("set DB_POOL_SIZE", "DB POOL SIZE"),
    ],
)
def test_paths_and_identifiers_are_also_indexed_by_their_parts(text: str, added: str) -> None:
    assert searchable(text) == f"{text} {added}"


@pytest.mark.parametrize("text", ["Migrations must run first.", "değişken adları küçük harfle yazılır"])
def test_ordinary_words_are_left_alone(text: str) -> None:
    assert searchable(text) == text
