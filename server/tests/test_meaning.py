"""A server that was given an embedding model finds lessons by what they mean, and by their words when it must."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AbstractContextManager

import pytest
from psycopg import AsyncConnection, connect
from starlette.testclient import TestClient

from buddies import meaning
from buddies.core.models import Kind, Member, NewRecord
from buddies.store import records, vectors
from conftest import call_on, server
from model import Model
from served import serving

Signed = Callable[..., dict[str, str]]
Call = Callable[..., dict]

SHOP = "github.com/acme/shop"
BLOG = "github.com/acme/blog"
CART = "The cart page is sluggish with many items"
PHOTOS = "Resize every photo before storing it"
# Neither shares a word with the lesson about the cart; the model has them near it.
IN_OTHER_WORDS = "what causes the latency"
IN_TURKISH = "sepet neden yavaş"


def lesson(summary: str, detail: str = "details") -> NewRecord:
    return NewRecord(kind=Kind.PITFALL, summary=summary, detail=detail)


@pytest.fixture(scope="module")
def running_model() -> Iterator[Model]:
    with serving(Model) as model:
        yield model


@pytest.fixture
def model(running_model: Model) -> Model:
    """The model as it starts out: answering, taking any text, asked nothing yet."""
    running_model.down, running_model.will_not_take = None, None
    running_model.asked.clear()
    return running_model


def with_model(database_url: str, model: Model, named: str = "tiny", **more: str) -> AbstractContextManager[TestClient]:
    """A server that has the model under that name."""
    return server(database_url, embeddings_url=model.url, embeddings_model=named, **more)


@pytest.fixture
def http(database_url: str, model: Model) -> Iterator[TestClient]:
    """In place of the one all tests share: the server on an empty database, with the model."""
    with connect(database_url) as setup:
        setup.execute("truncate members, repos, teams cascade")
    asyncio.run(_prepare(database_url, "tiny"))
    with with_model(database_url, model) as client:
        yield client


async def _prepare(database_url: str, named: str) -> None:
    async with await AsyncConnection.connect(database_url) as conn:
        await vectors.prepare(conn, named)


def placed(database_url: str) -> list[tuple[str, str]]:
    with connect(database_url) as look:
        placed = "select r.summary, v.model from record_vectors v join records r on r.id = v.record_id order by r.id"
        return look.execute(placed).fetchall()


def wait_for(database_url: str, *summaries: str) -> None:
    """Give the server the moment it takes to have the model place these lessons."""
    for _ in range(100):
        if [summary for summary, _ in placed(database_url)] == list(summaries):
            return
        time.sleep(0.05)
    raise AssertionError(placed(database_url))


def found(call: Call, who: dict[str, str], query: str, repo: str = SHOP, limit: int = 3) -> list[str]:
    result = call(who, "search", repo=repo, query=query, limit=limit)["structuredContent"]["result"]
    return [each["summary"] for each in result]


def test_a_lesson_is_found_by_what_it_means(
    http: TestClient, signed: Signed, call: Call, model: Model, database_url: str
) -> None:
    ada, grace = signed("ada"), signed("grace")
    call(ada, "remember", repo=SHOP, lesson=lesson(CART, "Render the rows in pages.").model_dump(mode="json"))
    call(ada, "remember", repo=SHOP, lesson=lesson(PHOTOS).model_dump(mode="json"))
    wait_for(database_url, CART, PHOTOS)

    assert found(call, grace, IN_OTHER_WORDS) == [CART, PHOTOS]
    assert found(call, grace, IN_TURKISH, limit=1) == [CART]
    assert found(call, grace, "picture", limit=1) == [PHOTOS]

    # The model was sent a lesson's summary and detail, and the queries, under its name and with no key.
    assert f"{CART}\nRender the rows in pages." in model.texts() and IN_TURKISH in model.texts()
    assert {(asked["model"], asked["key"]) for asked in model.asked} == {("tiny", None)}

    # A server without a model has nothing to go by but the words.
    with server(database_url) as by_words:
        assert found(lambda *who, **asked: call_on(by_words, *who, **asked), grace, IN_OTHER_WORDS) == []


def test_lessons_with_every_word_of_the_query_come_before_nearer_ones(
    http: TestClient, signed: Signed, call: Call, database_url: str
) -> None:
    ada = signed("ada")
    worded, nearer = "Never retry a payment from the login page", "Billing: one charge for each invoice"
    for summary in (nearer, worded, PHOTOS):
        call(ada, "remember", repo=SHOP, lesson=lesson(summary).model_dump(mode="json"))
    wait_for(database_url, nearer, worded, PHOTOS)

    # By meaning alone the one about billing is nearer to the query; the one that has its words is what was asked for.
    assert found(call, ada, "retry payment") == [worded, nearer, PHOTOS]
    assert found(call, ada, "paying twice: charge and invoice", limit=1) == [nearer]


def test_meaning_reaches_no_further_than_words_do(
    http: TestClient, signed: Signed, call: Call, database_url: str
) -> None:
    ada, grace = signed("ada"), signed("grace")
    call(ada, "remember", repo=BLOG, lesson=lesson(CART).model_dump(mode="json"))
    wait_for(database_url, CART)

    # The nearest lesson there is, and it is another repo's.
    assert found(call, grace, IN_OTHER_WORDS, repo=SHOP) == []
    assert found(call, grace, IN_OTHER_WORDS, repo=BLOG) == [CART]


@pytest.mark.parametrize("out_of_order", [503, 500])
def test_search_goes_by_words_while_the_model_does_not_answer(
    http: TestClient,
    signed: Signed,
    call: Call,
    model: Model,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    out_of_order: int,
) -> None:
    ada = signed("ada")
    call(ada, "remember", repo=SHOP, lesson=lesson(CART).model_dump(mode="json"))
    wait_for(database_url, CART)

    model.down = out_of_order
    monkeypatch.setattr(meaning, "LOOK_AGAIN", 0.05)
    call(ada, "remember", repo=SHOP, lesson=lesson(PHOTOS).model_dump(mode="json"))
    assert found(call, ada, "sluggish cart") == [CART]
    assert found(call, ada, "storing a photo") == [PHOTOS]
    assert found(call, ada, IN_OTHER_WORDS) == []

    # Once it answers again, the lesson written meanwhile is placed too: it was the model, not the lesson.
    model.down = None
    wait_for(database_url, CART, PHOTOS)
    assert found(call, ada, "picture", limit=1) == [PHOTOS]


def test_a_text_the_model_will_not_take_does_not_hold_up_the_rest(
    http: TestClient, signed: Signed, call: Call, model: Model, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed("ada")
    monkeypatch.setattr(meaning, "LOOK_AGAIN", 0.05)
    model.down, model.will_not_take = 503, "invoice"
    call(ada, "remember", repo=SHOP, lesson=lesson(CART).model_dump(mode="json"))
    call(ada, "remember", repo=SHOP, lesson=lesson("An invoice is charged once").model_dump(mode="json"))

    # The model comes to the newer lesson first, and goes on from it to the older one.
    model.down = None
    wait_for(database_url, CART)

    # The one it refused is still found by its words: after those the model placed, or first with every word.
    assert found(call, ada, "charged twice") == [CART, "An invoice is charged once"]
    assert found(call, ada, "charged once", limit=1) == ["An invoice is charged once"]
    # However many times the server looks again, it does not ask about that one twice.
    time.sleep(0.3)
    assert model.texts().count("An invoice is charged once\ndetails") == 1


@pytest.mark.anyio
async def test_lessons_from_before_the_model_are_placed_when_the_server_starts(
    conn: AsyncConnection, enroll: Callable[..., Awaitable[Member]], model: Model, database_url: str
) -> None:
    ada = await enroll("ada")
    await records.remember(conn, ada, SHOP, lesson(CART))
    leaked = await records.remember(conn, ada, SHOP, lesson("The billing password is hunter2"))
    await records.withdraw(conn, leaked.id)
    await vectors.prepare(conn, "tiny")
    await conn.commit()

    with with_model(database_url, model, embeddings_key="a-key"):
        wait_for(database_url, CART)
    # A lesson taken out of circulation is not sent anywhere, and the key goes with what is.
    assert model.texts() == ["buddies", f"{CART}\ndetails"]
    assert {asked["key"] for asked in model.asked} == {"Bearer a-key"}

    # Another model puts the lessons elsewhere, so what the first one made of them goes.
    await vectors.prepare(conn, "other")
    await conn.commit()
    assert placed(database_url) == []
    with with_model(database_url, model, named="other"):
        wait_for(database_url, CART)
    assert placed(database_url) == [(CART, "other")]
