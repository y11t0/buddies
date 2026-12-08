import pytest
from psycopg import AsyncConnection

from buddies.core.models import Kind, Member, NewRecord
from buddies.core.search import searchable
from buddies.store import limits, records
from search_cases import LESSONS, QUERIES, SUPERSEDES

pytestmark = pytest.mark.anyio

# Measured when the ranking was chosen: 41 of 43. The two misses are a query that
# shares no word with its lesson and one where a second lesson fits as well.
REQUIRED_FIRST = 40


async def test_the_right_lesson_comes_first_for_nearly_every_query(
    conn: AsyncConnection, ada: Member, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(limits.HOURLY, "records", ("author_id", "created_at", len(LESSONS)))
    ids = {}
    for key, repo, summary, detail in sorted(LESSONS, key=lambda lesson: lesson[0] in SUPERSEDES):
        lesson = NewRecord(kind=Kind.PITFALL, summary=summary, detail=detail, supersedes=ids.get(SUPERSEDES.get(key)))
        ids[key] = (await records.remember(conn, ada, repo, lesson)).id

    misses = []
    for query, repo, expected in QUERIES:
        found = [record.id for record in await records.search(conn, ada, repo, query, limit=3)]
        if found[:1] != [ids[expected]]:
            misses.append(query)

    assert len(QUERIES) - len(misses) >= REQUIRED_FIRST, f"wrong first result for: {misses}"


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
