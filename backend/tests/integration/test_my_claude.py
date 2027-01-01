"""« Mon Claude » par l'API et en base : choix, etat garde, secours dit une fois (ADR 0047)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from conftest import (
    BASE_URL,
    OWNER_EMAIL,
    OWNER_PASSWORD,
    create_user_sync,
    migrator_sql,
    wipe_identity,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from lorakus.ai.catalog import Catalog
from lorakus.ai.port import ChatRequest, Exhausted, ProviderError, StreamEvent
from lorakus.ai.router import Access, Closed, ModelRouter
from lorakus.ai.testing import FakeProvider, FakeReply
from lorakus.ai.usage import UsageStore
from lorakus.api.app import create_app
from lorakus.core.identity.service import IdentityService
from lorakus.core.my_claude.service import (
    LONGEST,
    PAID_RETRY,
    RETRY,
    MyClaudeGate,
    choose,
    my_claude,
)
from lorakus.db.database import Database
from lorakus.settings import get_settings
from lorakus_modules.assistant.service import KEY_ANSWERS, key_answers, nobody_answers

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
BACK = NOW + timedelta(hours=1, minutes=30)
PARIS = ZoneInfo("Europe/Paris")
URL = "/api/v1/account/chat-ai"
CHAT = "/api/v1/assistant/conversations"


# ------------------------------------------------------------------ en base
class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


async def _owner_and_other(identity: IdentityService) -> tuple[uuid.UUID, uuid.UUID]:
    owner, other = await identity.create_owner("a@example.com", OWNER_PASSWORD), uuid.uuid4()
    await migrator_sql(
        "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
        "VALUES (:id, 'b@example.com', 'x', 'user')",
        {"id": other},
    )
    return owner, other


@pytest.mark.anyio
async def test_it_is_the_default_of_the_owner_and_of_nobody_else(
    database: Database, identity: IdentityService
) -> None:
    owner, other = await _owner_and_other(identity)
    gate = MyClaudeGate(database)
    assert await gate.access(owner) == Access(chosen=True)
    assert await gate.access(other) == Access(chosen=False)
    async with database.transaction(other) as session:
        await choose(session, other, "my_claude")
    assert await gate.access(other) == Access(chosen=False)  # meme s'il le demande
    assert await gate.access(uuid.uuid4()) == Access(chosen=False)


@pytest.mark.anyio
async def test_a_limit_closes_until_its_hour_and_survives_a_restart(
    database: Database, identity: IdentityService
) -> None:
    owner, _ = await _owner_and_other(identity)
    clock = Clock()
    await MyClaudeGate(database, clock).answered(owner, Exhausted(BACK))  # usage payant commence

    again = MyClaudeGate(database, clock)  # un autre processus
    assert await again.access(owner) == Access(chosen=True, closed=Closed("limit", BACK))
    clock.now = BACK - timedelta(seconds=1)
    assert (await again.access(owner)).closed is not None
    clock.now = BACK
    assert await again.access(owner) == Access(chosen=True)  # retour tout seul


@pytest.mark.anyio
@pytest.mark.parametrize("until", [None, NOW, NOW - timedelta(days=1), NOW + LONGEST * 2])
async def test_a_limit_without_a_usable_hour_is_retried_later(
    database: Database, identity: IdentityService, until: datetime | None
) -> None:
    owner, _ = await _owner_and_other(identity)
    clock = Clock()
    gate = MyClaudeGate(database, clock)
    await gate.failed(owner, Closed("limit", until))
    assert await gate.access(owner) == Access(chosen=True, closed=Closed("limit"))
    clock.now = NOW + RETRY
    assert await gate.access(owner) == Access(chosen=True)


@pytest.mark.anyio
async def test_an_older_answer_does_not_open_a_running_limit(
    database: Database, identity: IdentityService
) -> None:
    owner, _ = await _owner_and_other(identity)
    clock = Clock()
    gate = MyClaudeGate(database, clock)
    for until in (None, BACK):
        await gate.failed(owner, Closed("limit", until))
        await gate.answered(owner, None)
        await gate.failed(owner, Closed("down"))
        assert (await gate.access(owner)).closed == Closed("limit", until)
    clock.now = BACK
    await gate.answered(owner, None)
    async with database.transaction(owner) as session:
        state = await my_claude(session, owner)
    assert (state.status, state.closed_until) == ("ok", None)


@pytest.mark.anyio
async def test_a_running_limit_is_never_shortened(
    database: Database, identity: IdentityService
) -> None:
    """Deux messages partis ensemble : le second echoue sans heure, ou avec une plus proche."""
    owner, _ = await _owner_and_other(identity)
    gate = MyClaudeGate(database, Clock())
    thursday = NOW + timedelta(days=5)
    await gate.answered(owner, Exhausted(thursday))
    assert await gate.announce(owner) == Closed("limit", thursday)
    await gate.failed(owner, Closed("limit"))
    await gate.failed(owner, Closed("limit", BACK))
    await gate.answered(owner, Exhausted(None))
    assert (await gate.access(owner)).closed == Closed("limit", thursday)
    assert await gate.announce(owner) is None  # rien n'a change
    later = thursday + timedelta(days=1)
    await gate.failed(owner, Closed("limit", later))
    assert (await gate.access(owner)).closed == Closed("limit", later)


@pytest.mark.anyio
@pytest.mark.parametrize("until", [None, NOW - timedelta(days=1), NOW + LONGEST * 2])
async def test_the_paid_usage_without_a_usable_hour_waits_longer(
    database: Database, identity: IdentityService, until: datetime | None
) -> None:
    """Chaque essai se paierait : pas toutes les 30 minutes."""
    owner, _ = await _owner_and_other(identity)
    clock = Clock()
    gate = MyClaudeGate(database, clock)
    await gate.answered(owner, Exhausted(until))
    clock.now = NOW + PAID_RETRY - timedelta(seconds=1)
    assert (await gate.access(owner)).closed == Closed("limit", NOW + PAID_RETRY)
    clock.now = NOW + PAID_RETRY
    assert await gate.access(owner) == Access(chosen=True)
    await gate.failed(owner, Closed("limit", until, paid=True))  # dit par une erreur
    assert (await gate.access(owner)).closed == Closed("limit", clock.now + PAID_RETRY)
    later = clock.now + timedelta(days=2)
    await gate.failed(owner, Closed("limit", later, paid=True))  # l'heure d'Anthropic d'abord
    assert (await gate.access(owner)).closed == Closed("limit", later)


@pytest.mark.anyio
async def test_the_last_trouble_is_known_but_it_is_tried_again(
    database: Database, identity: IdentityService
) -> None:
    owner, _ = await _owner_and_other(identity)
    gate = MyClaudeGate(database, Clock())
    for reason in ("refused", "down"):
        await gate.failed(owner, Closed(reason, NOW + RETRY))  # seule une limite a une heure
        assert await gate.access(owner) == Access(chosen=True, closed=None, trouble=reason)
        async with database.transaction(owner) as session:
            assert (await my_claude(session, owner)).closed_until is None


@pytest.mark.anyio
async def test_each_change_is_said_once(database: Database, identity: IdentityService) -> None:
    owner, _ = await _owner_and_other(identity)
    clock = Clock()
    gate = MyClaudeGate(database, clock)
    assert await gate.announce(owner) is None
    await gate.answered(owner, None)
    assert await gate.announce(owner) is None

    for _ in range(2):  # la meme panne, deux messages
        await gate.failed(owner, Closed("down"))
        said = await gate.announce(owner)
        assert said == (Closed("down") if _ == 0 else None)
    await gate.failed(owner, Closed("refused"))
    assert await gate.announce(owner) == Closed("refused")
    await gate.failed(owner, Closed("limit", BACK))
    assert await gate.announce(owner) == Closed("limit", BACK)
    assert await gate.announce(owner) is None
    clock.now = BACK
    await gate.failed(owner, Closed("limit", BACK + timedelta(hours=5)))  # la fenetre suivante
    assert await gate.announce(owner) == Closed("limit", BACK + timedelta(hours=5))

    async with database.transaction(owner) as session:
        await choose(session, owner, "api_key")
    assert await gate.announce(owner) is None  # la cle a ete choisie : rien a dire
    async with database.transaction(owner) as session:
        await choose(session, owner, "my_claude")
    assert await gate.announce(owner) is not None  # il vient de le redemander


@pytest.mark.anyio
async def test_one_account_never_sees_or_writes_anothers_state(
    database: Database, identity: IdentityService
) -> None:
    owner, other = await _owner_and_other(identity)
    await MyClaudeGate(database).failed(owner, Closed("down"))
    async with database.transaction(other) as session:
        assert await session.scalar(text("SELECT count(*) FROM lorakus.core_my_claude")) == 0
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with database.transaction(other) as session:
            await session.execute(
                text("INSERT INTO lorakus.core_my_claude (user_id) VALUES (:id)"), {"id": owner}
            )
    for choice, status, until in (
        ("autre", "ok", None),
        ("my_claude", "x", None),
        ("my_claude", "ok", NOW),
    ):
        with pytest.raises(IntegrityError, match="ck_core_my_claude"):
            await migrator_sql(
                "INSERT INTO lorakus.core_my_claude (user_id, choice, status, closed_until) "
                "VALUES (:id, :choice, :status, CAST(:until AS timestamptz))",
                {"id": other, "choice": choice, "status": status, "until": until},
            )


# ------------------------------------------------------------------ la phrase
@pytest.mark.parametrize(
    ("closed", "line"),
    [
        (
            Closed("limit", BACK),
            "Mon Claude a atteint sa limite : la clé API répond jusqu'à 14 h 30.",
        ),
        (
            Closed("limit", NOW + timedelta(hours=20)),
            "Mon Claude a atteint sa limite : la clé API répond jusqu'à demain, 9 h.",
        ),
        (
            Closed("limit", NOW + timedelta(hours=44)),
            "Mon Claude a atteint sa limite : la clé API répond jusqu'au 22 novembre, 9 h.",
        ),
        (
            Closed("limit", datetime(2026, 12, 1, 8, 5, tzinfo=UTC)),
            "Mon Claude a atteint sa limite : la clé API répond jusqu'au 1er décembre, 9 h 05.",
        ),
        (Closed("limit"), "Mon Claude a atteint sa limite : la clé API répond à sa place."),
        (Closed("refused"), "Mon Claude est à reconnecter : la clé API répond à sa place."),
        (Closed("down"), "Mon Claude ne répond pas : la clé API répond à sa place."),
    ],
)
def test_the_sentence_of_the_chat(closed: Closed, line: str) -> None:
    assert key_answers(closed, NOW, PARIS) == line


# ------------------------------------------------------------------ par l'API
def use(
    client: TestClient, mine: FakeProvider | None, key: FakeProvider | None, budget: str = "3"
) -> None:
    app = cast(FastAPI, client.app)
    providers = {p.name: p for p in (mine, key) if p is not None}
    app.state.ai = ModelRouter(
        Catalog.load(),
        providers,
        UsageStore(app.state.database),
        monthly_budget_usd=Decimal(budget),
        gate=MyClaudeGate(app.state.database),
    )


def claude(*replies: str | FakeReply, fail: ProviderError | None = None) -> FakeProvider:
    return FakeProvider(
        replies=list(replies), external=True, provider_name="claude_code", fail_before=fail
    )


def api_key(*replies: str | FakeReply) -> FakeProvider:
    return FakeProvider(replies=list(replies), external=True, provider_name="anthropic")


@pytest.fixture
def owner() -> Iterator[TestClient]:
    asyncio.run(wipe_identity())
    with TestClient(create_app(), base_url=BASE_URL) as client:
        create_user_sync()
        login = {"email": OWNER_EMAIL, "password": OWNER_PASSWORD}
        assert client.post("/api/v1/auth/login", json=login).status_code == 204
        body = {"enabled": True}
        assert client.put("/api/v1/modules/assistant", json=body).status_code == 200
        yield client


def send(client: TestClient, conversation: str, message: str = "Salut") -> list[tuple[str, Any]]:
    url = f"{CHAT}/{conversation}/messages"
    with client.stream("POST", url, json={"content": message}) as response:
        body = "".join(response.iter_text())
    events: list[tuple[str, Any]] = []
    for block in body.strip().split("\n\n"):
        name, data = block.split("\n")
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def said(events: list[tuple[str, Any]]) -> tuple[list[str], str]:
    """(phrases de secours, texte de la reponse)."""
    lines = [d["label"] for n, d in events if n == "tool" and d["tool"] == KEY_ANSWERS]
    return lines, "".join(d["text"] for n, d in events if n == "delta")


def test_the_key_takes_over_says_it_once_and_gives_the_place_back(owner: TestClient) -> None:
    back = datetime.now(UTC) + timedelta(hours=2)
    mine = claude("De retour", fail=ProviderError("rate_limited", "", until=back))
    key = api_key("Un", "Deux")
    use(owner, mine, key)
    conversation = owner.post(CHAT).json()["id"]

    first = send(owner, conversation)
    assert first[0][0] == "tool"  # avant la reponse : rien ne se decale
    lines, answer = said(first)
    assert answer == "Un"
    assert len(lines) == 1 and lines[0].startswith("Mon Claude a atteint sa limite : la clé API")
    assert said(send(owner, conversation)) == ([], "Deux")
    assert len(mine.calls) == 1  # ferme : plus rien ne part vers lui

    # La phrase est gardee avec la reponse, et seulement avec elle.
    messages = owner.get(f"{CHAT}/{conversation}").json()["messages"]
    assert [[a["label"] for a in m["actions"]] for m in messages] == [[], lines, [], []]

    state = owner.get(URL).json()
    assert state == {
        "choice": "my_claude",
        "answering": "api_key",
        "my_claude": "limited",
        "limited_until": state["limited_until"],
        "api_key": "ready",
    }
    assert datetime.fromisoformat(state["limited_until"]) == back

    asyncio.run(
        migrator_sql("UPDATE lorakus.core_my_claude SET closed_until = now() - interval '1 s'")
    )
    mine.fail_before = None
    state = owner.get(URL).json()
    assert (state["my_claude"], state["limited_until"]) == ("untried", None)
    assert said(send(owner, conversation)) == ([], "De retour")
    assert owner.get(URL).json()["my_claude"] == "connected"


def test_the_hour_is_said_in_the_time_of_the_account(owner: TestClient) -> None:
    tokyo = ZoneInfo("Asia/Tokyo")
    assert owner.put("/api/v1/account/timezone", json={"timezone": tokyo.key}).status_code == 200
    back = datetime.now(UTC) + timedelta(days=3)
    use(owner, claude(fail=ProviderError("rate_limited", "", until=back)), api_key("Oui"))
    lines, _ = said(send(owner, owner.post(CHAT).json()["id"]))
    assert lines == [key_answers(Closed("limit", back), datetime.now(UTC), tokyo)]


def test_when_neither_can_answer_the_reply_says_why(owner: TestClient) -> None:
    mine, key = claude(fail=ProviderError("rate_limited", "")), api_key()
    use(owner, mine, key, budget="0")
    conversation = owner.post(CHAT).json()["id"]
    lines, answer = said(send(owner, conversation))
    assert (lines, answer) == ([], nobody_answers(Closed("limit"), NOW, PARIS, capped=True))
    assert answer.startswith("Mon Claude a atteint sa limite, et la clé API a atteint son plafond")
    assert key.calls == []
    state = owner.get(URL).json()
    assert (state["answering"], state["api_key"]) == (None, "capped")


def test_without_a_key_the_reply_says_until_when(owner: TestClient) -> None:
    back = datetime.now(UTC) + timedelta(days=3)
    use(owner, claude(fail=ProviderError("rate_limited", "", until=back)), None)
    _, answer = said(send(owner, owner.post(CHAT).json()["id"]))
    assert answer == nobody_answers(Closed("limit", back), datetime.now(UTC), PARIS, capped=False)
    assert "jusqu'au" in answer and "la clé API ne répond pas non plus" in answer


def test_the_real_app_is_wired_to_the_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rien n'est appele : seule l'adresse de la passerelle est donnee, comme en production."""
    asyncio.run(wipe_identity())
    monkeypatch.setenv("LORAKUS_CLAUDE_GATEWAY_URL", "http://claude:8080")
    get_settings.cache_clear()
    try:
        with TestClient(create_app(), base_url=BASE_URL) as client:
            create_user_sync()
            login = {"email": OWNER_EMAIL, "password": OWNER_PASSWORD}
            assert client.post("/api/v1/auth/login", json=login).status_code == 204
            found = client.get(URL).json()
            assert (found["my_claude"], found["answering"]) == ("untried", "my_claude")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_at_the_cap_my_claude_still_answers(owner: TestClient) -> None:
    use(owner, claude("Bonjour"), api_key(), budget="0")
    events = send(owner, owner.post(CHAT).json()["id"])
    assert said(events) == ([], "Bonjour")
    assert events[-1][1]["budget_warning"] is False
    assert owner.get(URL).json()["answering"] == "my_claude"


def test_a_breakdown_between_two_tools_is_said_during_the_answer(owner: TestClient) -> None:
    class OnceOnly(FakeProvider):
        async def chat_stream(self, model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
            if self.calls:
                raise ProviderError("unavailable", "")
            async for event in super().chat_stream(model, request):
                yield event

    mine = OnceOnly(
        replies=[FakeReply("Je regarde.", (("assistant__list_reminders", {}),))],
        external=True,
        provider_name="claude_code",
    )
    key = api_key("Rien de prévu.")
    use(owner, mine, key)
    events = send(owner, owner.post(CHAT).json()["id"])
    lines, answer = said(events)
    assert lines == ["Mon Claude ne répond pas : la clé API répond à sa place."]
    assert answer == "Je regarde.\n\nRien de prévu."
    assert events[-1][1]["status"] == "ok"
    assert len(key.calls[0][1].messages[-1].tool_results) == 1  # la cle reprend avec le resultat


def test_the_key_keeps_the_message_it_has_taken_over(owner: TestClient) -> None:
    """Une panne muette ne s'attend qu'une fois, et la reponse ne change plus de voix."""
    mine = claude("Jamais", fail=ProviderError("unavailable", ""))
    read = FakeReply("", (("assistant__list_reminders", {}),))
    use(owner, mine, api_key(read, read, "Rien de prévu."))
    tries: list[str] = []
    real = mine.chat_stream

    def counted(model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        tries.append(model)
        return real(model, request)

    mine.chat_stream = counted
    lines, answer = said(send(owner, owner.post(CHAT).json()["id"]))
    assert (len(lines), answer, len(tries)) == (1, "Rien de prévu.", 1)


def test_the_key_when_it_is_chosen(owner: TestClient) -> None:
    mine, key = claude("Non"), api_key("Oui")
    use(owner, mine, key)
    saved = owner.put(URL, json={"choice": "api_key"})
    assert saved.status_code == 200
    assert saved.json() == owner.get(URL).json()
    assert (saved.json()["choice"], saved.json()["answering"]) == ("api_key", "api_key")
    assert said(send(owner, owner.post(CHAT).json()["id"])) == ([], "Oui")
    assert mine.calls == []
    assert owner.put(URL, json={"choice": "autre"}).status_code == 422
    log = asyncio.run(
        migrator_sql(
            "SELECT details FROM lorakus.core_audit_events WHERE action = 'account.chat_ai_update'"
        )
    )
    assert [tuple(row) for row in log] == [({"choice": "api_key"},)]


@pytest.mark.parametrize(
    ("kind", "state"), [("misconfigured", "reconnect"), ("unavailable", "down")]
)
def test_a_state_that_does_not_work_is_never_shown_as_answering(
    owner: TestClient, kind: Any, state: str
) -> None:
    use(owner, claude(fail=ProviderError(kind, "")), api_key("Oui"))
    send(owner, owner.post(CHAT).json()["id"])
    found = owner.get(URL).json()
    assert (found["my_claude"], found["answering"]) == (state, "api_key")


def test_without_a_gateway_nothing_changes(owner: TestClient) -> None:
    key = api_key("Bonjour")
    use(owner, None, key)
    assert owner.get(URL).json() == {
        "choice": "my_claude",
        "answering": "api_key",
        "my_claude": "absent",
        "limited_until": None,
        "api_key": "ready",
    }
    events = send(owner, owner.post(CHAT).json()["id"])
    assert said(events) == ([], "Bonjour")
    assert [name for name, _ in events] == ["delta", "done"]
    assert asyncio.run(migrator_sql("SELECT 1 FROM lorakus.core_my_claude")) == []


def test_another_account_has_no_my_claude(owner: TestClient) -> None:
    use(owner, claude("Non"), api_key("Oui"))
    asyncio.run(migrator_sql("UPDATE lorakus.core_users SET role = 'user'"))
    assert owner.get(URL).json()["my_claude"] == "absent"
    assert said(send(owner, owner.post(CHAT).json()["id"])) == ([], "Oui")


def test_the_general_switch_pauses_both(owner: TestClient) -> None:
    use(owner, claude(), api_key())
    cast(Any, cast(FastAPI, owner.app).state.ai)._kill_switch = True
    found = owner.get(URL).json()
    assert (found["answering"], found["my_claude"], found["api_key"]) == (None, "paused", "paused")


def test_the_choice_is_in_the_export_and_needs_a_session(owner: TestClient) -> None:
    owner.put(URL, json={"choice": "api_key"})
    exported = owner.get("/api/v1/data/export")
    assert exported.json()["account"]["chat_ai"]["choice"] == "api_key"
    owner.cookies.clear()
    assert owner.get(URL).status_code == 401
    assert owner.put(URL, json={"choice": "api_key"}).status_code == 401
