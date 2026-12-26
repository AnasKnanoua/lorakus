"""Une liste de changements validee d'un seul clic (PR 64c, ADR 0040).

Deux moities : la route du Core (ordre, echecs isoles, jamais une action sensitive), avec des
outils factices ; puis le chat, avec les vrais outils et un modele scripte.
"""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import date
from typing import Any, cast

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
from pydantic import BaseModel
from sqlalchemy import text
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD, of, requests, send, text_of, use_model
from test_chat_tools import conversation as conversation  # fixture
from test_chat_tools import owner as owner  # fixture
from test_task_tools import fix_clock, seed

from lorakus.ai.catalog import Catalog
from lorakus.ai.testing import FakeReply
from lorakus.api.app import create_app
from lorakus.core.identity.passwords import HASHER
from lorakus.core.modules.manifest import ModuleManifest
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.planning.service import NewTask, add_task
from lorakus.core.tools.runtime import MAX_GROUP, Decision, ToolRuntime
from lorakus.core.tools.spec import ToolCall, ToolError, ToolSpec
from lorakus_modules.assistant.config import AssistantConfig
from lorakus_modules.assistant.service import (
    CUT_SHORT,
    MAX_CARDS,
    MAX_OUTPUT_TOKENS,
    MAX_TOOL_CALLS,
    TOO_MANY_CHANGES,
    AssistantService,
    Delta,
)

pytestmark = pytest.mark.integration

DECIDE = "/api/v1/tools/confirmations/decide"
ADD_TASK, MOVE_TASK, COMPLETE_TASK, DELETE_TASK, LIST_TASKS = (
    f"assistant__{name}"
    for name in ("add_task", "move_task", "complete_task", "delete_task", "list_tasks")
)
executed: list[str] = []


class NoteIn(BaseModel):
    text: str


async def _write(call: ToolCall, args: NoteIn) -> dict[str, Any]:
    """Ecrit vraiment dans la transaction de la ligne, puis echoue si la note le demande."""
    await add_task(call.session, call.user_id, NewTask(args.text))
    if args.text.startswith("refus"):
        raise ToolError("Cette note existe déjà.")
    if args.text.startswith("bogue"):
        raise RuntimeError("detail technique")
    if args.text.startswith("base"):
        await call.session.execute(text("SELECT 1/0"))
    executed.append(args.text)
    return {"ok": True}


async def _summary(_call: ToolCall, args: NoteIn) -> str:
    return f"Noter « {args.text} »"


def _tool(name: str, risk: Any, **extra: Any) -> ToolSpec:
    return ToolSpec(f"alpha.{name}", name, risk, NoteIn, _write, summary=_summary, **extra)


@pytest.fixture
def client() -> Iterator[TestClient]:
    asyncio.run(wipe_identity())
    executed.clear()
    registry = ModuleRegistry(
        [
            ModuleManifest(
                id="alpha",
                name="alpha",
                version="0.1.0",
                requires_core=">=0.1,<1.0",
                description="Module factice",
                tools=[
                    _tool("note", "write"),
                    _tool("pay", "sensitive"),
                    _tool("forget", "sensitive", proof_exempt=True),
                    _tool("drop", "write", alone=True),
                ],
            )
        ]
    )
    with TestClient(create_app(registry), base_url=BASE_URL) as test_client:
        create_user_sync()
        login = {"email": OWNER_EMAIL, "password": OWNER_PASSWORD}
        assert test_client.post("/api/v1/auth/login", json=login).status_code == 204
        response = test_client.put("/api/v1/modules/alpha", json={"enabled": True})
        assert response.status_code == 200
        yield test_client


def pending(client: TestClient, note: str, tool: str = "note") -> str:
    response = client.post(f"/api/v1/tools/alpha.{tool}", json={"arguments": {"text": note}})
    assert response.status_code == 202
    return str(response.json()["confirmation_id"])


def decide(
    client: TestClient, confirm: list[str] | None = None, refuse: list[str] | None = None
) -> list[tuple[str, str | None]]:
    ids = [*(refuse or []), *(confirm or [])]
    response = client.post(DECIDE, json={"confirm": confirm or [], "refuse": refuse or []})
    assert response.status_code == 200, response.text
    assert [d["confirmation_id"] for d in response.json()] == ids
    return [(d["status"], d["error"]) for d in response.json()]


def written() -> set[str]:
    return {str(r[0]) for r in asyncio.run(migrator_sql("SELECT title FROM lorakus.core_tasks"))}


# ------------------------------------------------------------------ la route
def test_ticked_lines_run_in_order_and_the_others_are_refused(client: TestClient) -> None:
    ids = [pending(client, n) for n in ("un", "deux", "trois", "quatre")]
    outcome = decide(client, confirm=[ids[2], ids[0], ids[3]], refuse=[ids[1]])
    assert outcome == [("cancelled", None), *[("confirmed", None)] * 3]
    assert executed == ["trois", "un", "quatre"]  # l'ordre recu, pas celui de la demande
    assert client.post(f"/api/v1/tools/confirmations/{ids[1]}").status_code == 409
    # Chaque ligne a sa trace, comme une carte seule, et ses arguments sont effaces.
    actions = [e["action"] for e in client.get("/api/v1/auth/audit").json()]
    assert actions.count("tools.execute") == 3 and actions.count("tools.cancel") == 1
    left = asyncio.run(migrator_sql("SELECT arguments::text FROM lorakus.core_tool_confirmations"))
    assert {row[0] for row in left} == {"{}"}


@pytest.mark.parametrize(
    ("note", "reason"),
    [
        ("refus", "Cette note existe déjà."),
        ("bogue", "L'action a échoué. Réessaie dans un instant."),
        ("base", "L'action a échoué. Réessaie dans un instant."),
    ],
)
def test_a_failing_line_says_why_and_stops_nothing(
    client: TestClient, note: str, reason: str
) -> None:
    before, failing, after = (pending(client, n) for n in ("avant", note, "après"))
    assert decide(client, confirm=[before, failing]) == [("confirmed", None), ("pending", reason)]
    assert written() == {"avant"}  # l'ecriture de la ligne en echec est annulee, elle seule
    assert decide(client, confirm=[failing, after]) == [("pending", reason), ("confirmed", None)]
    assert written() == {"avant", "après"}
    assert executed == ["avant", "après"]


@pytest.mark.parametrize("tool", ["pay", "forget", "drop"])
def test_an_action_that_goes_alone_is_never_run_by_the_list(client: TestClient, tool: str) -> None:
    """Sensible (preuve d'identite recente ou non, dispensee ou non) ou suppression : sa carte."""
    alone, line = pending(client, "seule", tool), pending(client, "ligne")
    outcome = decide(client, confirm=[alone, line])
    assert outcome == [
        ("pending", "Cette action se confirme seule, sur sa propre carte."),
        ("confirmed", None),
    ]
    assert executed == ["ligne"]
    # Elle attend toujours : sa carte marche encore, et la liste peut la refuser.
    other = pending(client, "autre", tool)
    assert client.post(f"/api/v1/tools/confirmations/{alone}").status_code == 200
    assert decide(client, refuse=[other]) == [("cancelled", None)]
    assert executed == ["ligne", "seule"]


def test_sending_the_same_list_again_runs_nothing_twice(client: TestClient) -> None:
    """Reseau coupe apres l'envoi : la seconde fois dit ce qui a ete fait, sans erreur."""
    done, refused = pending(client, "un"), pending(client, "deux")
    first = decide(client, confirm=[done], refuse=[refused])
    assert decide(client, confirm=[done], refuse=[refused]) == first
    assert executed == ["un"]
    # L'inverse n'est plus possible, et se dit.
    gone = "Cette action n'est plus disponible (déjà traitée ou"
    swapped = decide(client, confirm=[refused], refuse=[done])
    assert [s for s, _ in swapped] == ["confirmed", "cancelled"]
    assert all(e is not None and e.startswith(gone) for _, e in swapped)
    assert executed == ["un"]


def test_expired_and_unknown_lines_are_told(client: TestClient) -> None:
    expired, fine = pending(client, "un"), pending(client, "deux")
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_tool_confirmations SET expires_at = now() WHERE id = :id",
            {"id": uuid.UUID(expired)},
        )
    )
    outcome = decide(client, confirm=[expired, str(uuid.uuid4()), fine])
    assert [s for s, _ in outcome] == ["expired", "expired", "confirmed"]
    assert outcome[0][1] is not None and outcome[1][1] is not None
    assert executed == ["deux"]


def test_a_line_whose_module_was_turned_off_says_it_simply(client: TestClient) -> None:
    line = pending(client, "un")
    assert client.put("/api/v1/modules/alpha", json={"enabled": False}).status_code == 200
    [(status, error)] = decide(client, confirm=[line])
    assert status == "pending" and error is not None
    assert "désactivée" in error and "alpha" not in error
    single = client.post(f"/api/v1/tools/confirmations/{line}")
    assert single.status_code == 409 and "alpha" not in single.json()["detail"]
    assert executed == []


def test_two_simultaneous_clicks_run_each_line_once(client: TestClient) -> None:
    runtime: ToolRuntime = client.app.state.tools  # type: ignore[attr-defined]
    user = uuid.UUID(client.get("/api/v1/auth/me").json()["id"])
    ids = [uuid.UUID(pending(client, n)) for n in ("un", "deux", "trois")]

    async def twice() -> list[list[Decision]]:
        return list(await asyncio.gather(*(runtime.decide(user, ids, []) for _ in range(2))))

    for outcome in asyncio.run(twice()):
        assert [(d.status, d.error) for d in outcome] == [("confirmed", None)] * 3
    assert executed == ["un", "deux", "trois"]


def test_a_malformed_list_is_refused_whole(client: TestClient) -> None:
    line = pending(client, "un")
    many = [str(uuid.uuid4()) for _ in range(MAX_GROUP)]
    for body in (
        {},
        {"confirm": [line], "refuse": [line]},
        {"confirm": [line, line]},
        {"confirm": [line, *many]},
        {"confirm": [line], "refuse": many},
        {"confirm": ["decide"]},
        {"confirm": [line], "force": True},
    ):
        assert client.post(DECIDE, json=body).status_code == 422, body
    assert executed == []


def test_someone_else_can_decide_nothing(client: TestClient) -> None:
    line = pending(client, "un")
    stranger = TestClient(cast(FastAPI, client.app), base_url=BASE_URL)
    assert stranger.post(DECIDE, json={"confirm": [line]}).status_code == 401
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
            "VALUES (:id, :email, :hash, 'user')",
            {"id": uuid.uuid4(), "email": OTHER_EMAIL, "hash": HASHER.hash(OTHER_PASSWORD)},
        )
    )
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert stranger.post("/api/v1/auth/login", json=login).status_code == 204
    assert stranger.put("/api/v1/modules/alpha", json={"enabled": True}).status_code == 200
    for body in ({"confirm": [line]}, {"refuse": [line]}):
        [decision] = stranger.post(DECIDE, json=body).json()
        assert decision["status"] == "expired" and decision["error"]
    assert executed == []
    assert decide(client, confirm=[line]) == [("confirmed", None)]


# ------------------------------------------------------------------- le chat
DAY = date(2026, 11, 27)


def tasks() -> dict[str, tuple[str, Any, str]]:
    rows = asyncio.run(migrator_sql("SELECT title, id, due_on, status FROM lorakus.core_tasks"))
    return {str(r[0]): (str(r[1]), r[2], str(r[3])) for r in rows}


def given(client: TestClient, *titles: str) -> dict[str, str]:
    """Horloge fixe et taches deja dans la liste ; leurs identifiants par titre."""
    fix_clock(client)
    for title in titles:
        seed(lambda session, user, title=title: add_task(session, user, NewTask(title)))
    return {title: row[0] for title, row in tasks().items()}


def test_one_sentence_several_changes_one_click(owner: TestClient, conversation: str) -> None:
    """Bout en bout : trois changements et une suppression en une phrase. La liste fait les
    trois ; la suppression attend sur sa carte ; la conversation rechargee le dit."""
    ids = given(owner, "Exposé", "TP", "Vieille tâche")
    use_model(
        owner,
        FakeReply("", tool_calls=((LIST_TASKS, {}),)),
        FakeReply(
            "",
            tool_calls=(
                (MOVE_TASK, {"task_id": ids["Exposé"], "due_on": DAY.isoformat()}),
                (COMPLETE_TASK, {"task_id": ids["TP"]}),
                (DELETE_TASK, {"task_id": ids["Vieille tâche"]}),
                (ADD_TASK, {"title": "Acheter du pain"}),
            ),
        ),
        "Valide-les ci-dessous.",
    )
    events = send(owner, conversation, "Décale l'exposé, TP fini, supprime la vieille, et du pain")
    cards = of(events, "card")
    assert [c["risk"] for c in cards] == ["write", "write", "sensitive", "write"]
    assert [c["groupable"] for c in cards] == [True, True, False, True]
    assert text_of(events) == "Valide-les ci-dessous."  # rien ne manque : aucun avis
    assert set(tasks()) == {"Exposé", "TP", "Vieille tâche"}

    listed = [c["confirmation_id"] for c in cards if c["groupable"]]
    assert decide(owner, confirm=listed) == [("confirmed", None)] * 3
    now = tasks()
    assert now["Exposé"][1] == DAY and now["TP"][2] == "done"
    assert "Acheter du pain" in now and "Vieille tâche" in now
    reply = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert [a["groupable"] for a in reply["actions"] if a["kind"] == "card"] == [
        c["groupable"] for c in cards
    ]
    states = [a["status"] for a in reply["actions"] if a["kind"] == "card"]
    assert states == ["confirmed", "confirmed", "pending", "confirmed"]


def test_a_line_undone_by_an_earlier_one_is_refused_clearly(
    owner: TestClient, conversation: str
) -> None:
    ids = given(owner, "Exposé")
    use_model(
        owner,
        FakeReply(
            "",
            tool_calls=(
                (COMPLETE_TASK, {"task_id": ids["Exposé"]}),
                (MOVE_TASK, {"task_id": ids["Exposé"], "due_on": DAY.isoformat()}),
                # Modifier ce qui n'est que propose : l'identifiant n'existe pas, aucune carte.
                (ADD_TASK, {"title": "Nouvelle"}),
                (MOVE_TASK, {"task_id": str(uuid.uuid4()), "due_on": DAY.isoformat()}),
            ),
        ),
        "Valide.",
    )
    cards = of(send(owner, conversation, "Fini, et décale-le"), "card")
    assert len(cards) == 3
    assert decide(owner, confirm=[c["confirmation_id"] for c in cards]) == [
        ("confirmed", None),
        ("pending", "Cette tâche est déjà terminée."),
        ("confirmed", None),
    ]


def _adds(count: int) -> tuple[tuple[str, dict[str, Any]], ...]:
    return tuple((ADD_TASK, {"title": f"Tâche {n}"}) for n in range(count))


def test_a_full_list_fits_with_the_reads_before_it(owner: TestClient, conversation: str) -> None:
    provider = use_model(
        owner,
        FakeReply("", tool_calls=((LIST_TASKS, {}),) * (MAX_TOOL_CALLS - MAX_CARDS)),
        FakeReply("", tool_calls=_adds(MAX_CARDS)),
        "Valide.",
    )
    events = send(owner, conversation, "Beaucoup de choses")
    cards = of(events, "card")
    assert len(cards) == MAX_CARDS == MAX_GROUP
    assert text_of(events) == "Valide."
    assert decide(owner, confirm=[c["confirmation_id"] for c in cards]) == (
        [("confirmed", None)] * MAX_CARDS
    )
    # La limite de sortie atteint bien le modele : celle de la requete et celle du routage.
    assert Catalog.load().route("chat").max_output_tokens == MAX_OUTPUT_TOKENS == 8192
    assert {r.max_output_tokens for r in requests(provider)} == {MAX_OUTPUT_TOKENS}


@pytest.mark.parametrize(
    "calls",
    [
        pytest.param((_adds(MAX_CARDS + 1),), id="trop de changements"),
        pytest.param((_adds(MAX_CARDS), (_adds(MAX_CARDS + 1)[-1],)), id="au tour suivant"),
        pytest.param((((LIST_TASKS, {}),) * MAX_TOOL_CALLS + _adds(1),), id="trop de demandes"),
    ],
)
def test_what_does_not_fit_is_said_by_the_code(
    owner: TestClient, conversation: str, calls: tuple[Any, ...]
) -> None:
    use_model(owner, *(FakeReply("", tool_calls=c) for c in calls), "Tout est prêt.")
    events = send(owner, conversation, "Beaucoup trop de choses")
    assert text_of(events) == f"Tout est prêt.\n\n{TOO_MANY_CHANGES}"
    reply = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert reply["content"].endswith(TOO_MANY_CHANGES)  # garde au rechargement


def test_asking_again_for_a_shown_card_is_not_a_missing_change(
    owner: TestClient, conversation: str
) -> None:
    use_model(
        owner,
        FakeReply("", tool_calls=_adds(MAX_CARDS)),
        FakeReply("", tool_calls=_adds(MAX_CARDS)),
        "Valide.",
    )
    assert text_of(send(owner, conversation, "Plein de choses")) == "Valide."


def test_a_reply_cut_in_the_middle_never_runs_its_last_request(
    owner: TestClient, conversation: str
) -> None:
    """La limite de sortie coupe la derniere demande : ses arguments illisibles deviennent {},
    ce qu'un outil sans argument obligatoire (cadre du jour) prendrait pour une demande."""
    provider = use_model(
        owner,
        FakeReply(
            "",
            tool_calls=((ADD_TASK, {"title": "Entière"}), (LIST_TASKS, {})),
            stop_reason="max_tokens",
        ),
        "Valide.",
    )
    events = send(owner, conversation, "Deux choses")
    assert [c["tool"] for c in of(events, "card")] == ["assistant.add_task"]
    assert of(events, "tool") == []  # la demande coupee n'a pas ete executee
    whole, cut = requests(provider)[1].messages[-1].tool_results
    assert not whole.is_error and cut.is_error and "coupée" in cut.content
    assert text_of(events) == f"Valide.\n\n{CUT_SHORT}"


@pytest.mark.parametrize("before", [(), (FakeReply("", tool_calls=_adds(2)),)], ids=["0", "2"])
def test_a_reply_cut_before_any_request_is_told_too(
    owner: TestClient, conversation: str, before: tuple[FakeReply, ...]
) -> None:
    use_model(owner, *before, FakeReply("Je propose aussi", stop_reason="max_tokens"))
    events = send(owner, conversation, "Plusieurs choses")
    assert len(of(events, "card")) == 2 * len(before)
    assert text_of(events) == f"Je propose aussi\n\n{CUT_SHORT}"


def test_leaving_before_the_end_keeps_the_warning(owner: TestClient, conversation: str) -> None:
    """Le telephone se verrouille apres la derniere carte : la reponse rechargee le dit encore."""
    use_model(owner, FakeReply("", tool_calls=_adds(MAX_CARDS + 1)), "Valide ci-dessous.")
    state = cast(FastAPI, owner.app).state
    user = uuid.UUID(owner.get("/api/v1/auth/me").json()["id"])

    async def leave() -> None:
        service = AssistantService(state.database, state.ai, tools=state.tools)
        turn = await service.start_turn(user, uuid.UUID(conversation), "Trop", AssistantConfig())
        reply = service.play(turn)
        async for event in reply:
            if isinstance(event, Delta):
                break  # premier mot apres les cartes
        await reply.aclose()

    asyncio.run(leave())
    saved = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert saved["status"] == "interrupted"
    assert saved["content"].endswith(TOO_MANY_CHANGES)
    assert len([a for a in saved["actions"] if a["kind"] == "card"]) == MAX_CARDS
