import pytest
from psycopg import AsyncConnection

from buddies.core.models import Kind, Member, NewRecord
from buddies.core.search import searchable
from buddies.store import limits, records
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


async def _found(
    conn: AsyncConnection, ada: Member, monkeypatch: pytest.MonkeyPatch, lessons: Lessons, queries: Queries
) -> tuple[int, int]:
    """For how many of the queries the right lesson comes first, and for how many among the first three."""
    monkeypatch.setitem(limits.HOURLY, "records", ("author_id", "created_at", len(lessons)))
    ids = {}
    for key, repo, summary, detail in sorted(lessons, key=lambda lesson: lesson[0] in SUPERSEDES):
        lesson = NewRecord(kind=Kind.PITFALL, summary=summary, detail=detail, supersedes=ids.get(SUPERSEDES.get(key)))
        ids[key] = (await records.remember(conn, ada, repo, lesson)).id

    places = []
    for query, repo, expected in queries:
        found = [record.id for record in await records.search(conn, ada, repo, query, limit=3)]
        places.append(found.index(ids[expected]) if ids[expected] in found else None)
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
