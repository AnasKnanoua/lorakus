"""Un devoir dit sans sa date se note quand meme, et sa date le complete ensuite (D-AP).

Le 2027-01-02, un long message dicte finissait par des devoirs sans date : aucun n'a ete note, et
rien ne le disait. Ici, tout le parcours par le chat : la carte « a preciser », « deux devoirs »,
la date dite plus tard, et ce que Lorakus lit quand on lui demande quoi faire.

Repere : mercredi 18 novembre 2026 a Ankara. Le modele est un faux scripte.
"""

import asyncio
import json
import uuid
from datetime import date, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_academic_api import BASE, LIST_TASKS, assessment, course, done, opened
from test_chat_tools import of, requests, send, use_model
from test_day_planning import PLAN, tool_result
from test_homework_never_lost import ADD, report_of, set_now
from test_task_tools import confirm, set_timezone, tasks
from test_today import DAY, at

from lorakus.ai.testing import FakeReply
from lorakus.core.planning import service as planning
from lorakus_modules.assistant.config import AssistantConfig
from lorakus_modules.assistant.service import AssistantService, Card

pytestmark = pytest.mark.integration

conversation = test_chat_tools.conversation
_assistant_owner = test_chat_tools.owner
FRIDAY = "2026-11-20"
FRIDAY_LINE = "Échéance : vendredi 20 novembre 2026 (dans 2 jours)"
UNKNOWN = "Échéance : à préciser"


@pytest.fixture
def owner(request: pytest.FixtureRequest) -> TestClient:
    client = cast(TestClient, request.getfixturevalue("_assistant_owner"))
    for module in ("focus", "academic"):
        assert client.put(f"/api/v1/modules/{module}", json={"enabled": True}).status_code == 200
    set_timezone(client, "Europe/Istanbul")
    set_now(client, at(9, 0, DAY))
    return client


class Chat:
    """Il parle, le modele demande l'outil : la carte, ou le refus que le modele lit."""

    def __init__(self, client: TestClient, conversation: str) -> None:
        self.client, self.conversation = client, conversation

    def ask(self, *wanted: dict[str, Any]) -> list[dict[str, Any]]:
        calls = tuple((ADD, arguments) for arguments in wanted)
        self.provider = use_model(self.client, FakeReply("", tool_calls=calls), "Voilà.")
        return of(send(self.client, self.conversation, "J'ai un devoir"), "card")

    def card(self, **arguments: Any) -> dict[str, Any]:
        [card] = self.ask(arguments)
        return card

    def refusal(self, **arguments: Any) -> str:
        assert self.ask(arguments) == []
        result = requests(self.provider)[1].messages[-1].tool_results[0]
        assert result.is_error
        return str(result.content)

    def note(self, **arguments: Any) -> list[str]:
        card = self.card(**arguments)
        assert confirm(self.client, card) == 200
        return cast(list[str], card["summary"].split("\n"))


@pytest.fixture
def chat(owner: TestClient, conversation: str) -> Chat:
    return Chat(owner, conversation)


def noted(client: TestClient) -> list[tuple[str | None, str, str | None]]:
    """Cours, titre et date de chaque evaluation ouverte ; sa tache dit la meme date."""
    rows = [(a["course_name"], a["title"], a["due_on"]) for a in opened(client)]
    dates = [
        (t["title"], t["due_on"] and t["due_on"].isoformat()) for t in tasks(client, whole=True)
    ]
    said = [(f"{c} : {t}" if c else t, due) for c, t, due in rows]
    assert sorted(said, key=str) == sorted(dates, key=str)
    return sorted(rows, key=str)


def test_it_is_noted_without_a_date(owner: TestClient, chat: Chat) -> None:
    card = chat.card(course="Maths", title="DM 3")
    assert card["summary"].split("\n") == [
        "Ajouter un devoir : « DM 3 »",
        "Cours : Maths (nouveau cours)",
        UNKNOWN,
    ]
    assert opened(owner) == []  # rien sans son geste
    assert confirm(owner, card) == 200
    assert noted(owner) == [("Maths", "DM 3", None)]
    [found] = opened(owner)
    assert (found["days_left"], found["overdue"]) == (None, False)
    assert chat.note(kind="examen")[1:] == ["Sans cours", "Date : à préciser"]


def said(client: TestClient, conversation: str, final: str, *wanted: dict[str, Any]) -> str:
    """Ce qu'il lit, puis ce que la conversation garde : le meme texte."""
    use_model(client, FakeReply("", tool_calls=tuple((ADD, w) for w in wanted)), final)
    events = send(client, conversation, "J'ai deux devoirs de maths et un de chimie")
    shown = "".join(e["text"] for e in of(events, "delta"))
    kept = client.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"]
    assert kept[-1]["content"] == shown.strip()
    return shown.strip()


def test_the_date_the_model_forgets_is_asked_by_the_code(
    owner: TestClient, conversation: str
) -> None:
    """Essai reel du 2027-01-02 : les cartes des devoirs etaient la, aucune question sur la date."""
    wanted = [{"course": "maths", "count": 2}, {"course": "chimie", "title": "<b>TP"}]
    dated = {"course": "physique", "due_on": FRIDAY}
    question = (
        "Sans date pour l'instant : maths : 2 devoirs, chimie : \u2039b\u203aTP. "
        "C'est pour quand, si tu le sais ?"
    )
    done = "Tout est ci-dessous."
    assert said(owner, conversation, done, *wanted, dated) == f"{done}\n\n{question}"
    assert said(owner, conversation, "", {"kind": "examen"}) == (
        "Sans date pour l'instant : examen. C'est pour quand, si tu le sais ?"
    )
    # Le modele la demande, ou la date est dite : rien de plus.
    asked = "C'est pour quel jour ?"
    assert said(owner, conversation, asked, {"course": "histoire"}) == asked
    assert said(owner, conversation, done, {**dated, "title": "TP 9"}) == done
    # Redemandee pendant que sa carte attend : aucune nouvelle carte, la date manque toujours.
    again = said(owner, conversation, done, {"course": "histoire"})
    assert "Déjà à confirmer : histoire : Devoir. Si c'en est un autre" in again
    assert "\n\nSans date pour l'instant : histoire : devoir. " in again
    twice = said(owner, conversation, done, {"title": "DM", "course": "latin", "count": 2})
    assert "latin : 2 « DM ». " in twice


def test_leaving_before_the_end_keeps_the_question(owner: TestClient, conversation: str) -> None:
    """Telephone verrouille des que la carte est la : la reponse relue plus tard la demande."""
    state = cast(FastAPI, owner.app).state
    user = uuid.UUID(owner.get("/api/v1/auth/me").json()["id"])
    use_model(owner, FakeReply("", tool_calls=((ADD, {"course": "maths"}),)), "Jamais lu.")

    async def leave() -> None:
        service = AssistantService(state.database, state.ai, tools=state.tools)
        turn = await service.start_turn(
            user, uuid.UUID(conversation), "J'ai un devoir de maths", AssistantConfig()
        )
        events = service.play(turn)
        async for event in events:
            if isinstance(event, Card):
                break
        await events.aclose()

    asyncio.run(leave())
    saved = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert saved["status"] == "interrupted" and len(saved["actions"]) == 1
    assert saved["content"] == (
        "Sans date pour l'instant : maths : devoir. C'est pour quand, si tu le sais ?"
    )


def test_several_cards_in_one_message_each_noted(owner: TestClient, chat: Chat) -> None:
    cards = chat.ask(
        {"course": "Maths", "count": 2}, {"course": "Chimie"}, {"course": "Histoire", "count": 3}
    )
    assert [c["summary"].split("\n")[0] for c in cards] == [
        "Ajouter 2 devoirs : « Devoir 1 », « Devoir 2 »",
        "Ajouter un devoir : « Devoir »",
        "Ajouter 3 devoirs : « Devoir 1 », « Devoir 2 », « Devoir 3 »",
    ]
    assert [confirm(owner, card) for card in cards] == [200] * 3
    assert len(noted(owner)) == 6


def test_the_numbers_already_taken_are_skipped(owner: TestClient, chat: Chat) -> None:
    maths = course(owner, "Maths")
    assessment(owner, maths, title="devoir 1")
    first = assessment(owner, maths, title="Devoir 3", due_on=None)
    assert chat.note(course="Maths", count=2, estimate_minutes=60) == [
        "Ajouter 2 devoirs : « Devoir 2 », « Devoir 4 »",
        "Cours : Maths",
        UNKNOWN,
        "Durée estimée : 1 h chacun",
        "Encore sans date : « Maths : Devoir 3 »",
    ]
    # Termine, le numero est libre ; un autre cours a les siens.
    assert owner.post(f"{BASE}/assessments/{first['id']}/complete").status_code == 200
    assert chat.note(course="Maths", title="Devoir", count=2)[0].endswith("3 », « Devoir 5 »")
    assert len(opened(owner)) == 5 and len(done(owner)) == 1


def test_the_titles_of_the_card_never_come_from_the_model(owner: TestClient, chat: Chat) -> None:
    other = assessment(owner, None, title="Exposé", due_on=None)
    hidden = {"titles": ["Autre chose"], "waiting": [other["id"]]}
    assert chat.card(title="DM", **hidden)["summary"].split("\n")[0] == "Ajouter un devoir : « DM »"
    [spec] = [t for t in requests(chat.provider)[0].tools if t.name == ADD]
    shown = json.dumps(spec.input_schema)
    assert "waiting" not in shown and "titles" not in shown


def test_the_date_said_later_completes_the_homework(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", title="DM 3", weight=2)
    [before] = opened(owner)
    assert chat.note(course="maths", title="dm 3", due_on=FRIDAY, estimate_minutes=90) == [
        "Mettre la date : « DM 3 »",
        "Cours : Maths",
        FRIDAY_LINE,
        "Durée estimée : 1 h 30",
    ]
    [after] = opened(owner)
    assert (after["id"], after["due_on"]) == (before["id"], FRIDAY)
    assert (after["weight"], after["estimate_minutes"]) == (2, 90)  # rien d'efface
    assert noted(owner) == [("Maths", "DM 3", FRIDAY)]


def test_the_date_keeps_the_duration_already_said(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", title="DM 3", estimate_minutes=90)
    chat.note(course="Maths", title="DM 3", due_on=FRIDAY)
    [found] = opened(owner)
    assert (found["due_on"], found["estimate_minutes"]) == (FRIDAY, 90)


def test_neither_a_finished_one_nor_a_longer_title_takes_the_date(
    owner: TestClient, chat: Chat
) -> None:
    chat.note(course="Maths", title="DM")
    [first] = opened(owner)
    assert owner.post(f"{BASE}/assessments/{first['id']}/complete").status_code == 200
    chat.note(course="Maths", title="DM de géométrie")
    lines = chat.note(course="Maths", title="DM", due_on=FRIDAY)
    assert lines[0] == "Ajouter un devoir : « DM »"
    assert lines[-1] == "Encore sans date : « Maths : DM de géométrie »"


def test_which_one_is_asked_when_several_wait(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", count=2)
    said = chat.refusal(course="Maths", due_on=FRIDAY)
    assert "« Devoir 1 », « Devoir 2 »" in said and "C'est lequel" in said
    assert chat.note(course="Maths", title="Devoir 2", due_on=FRIDAY)[0].endswith(": « Devoir 2 »")
    # Il n'en reste qu'un : plus rien a demander.
    chat.note(course="Maths", due_on="2026-11-23")
    assert noted(owner) == [("Maths", "Devoir 1", "2026-11-23"), ("Maths", "Devoir 2", FRIDAY)]


def test_one_date_for_both(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", count=2)
    assert chat.note(course="Maths", count=2, due_on=FRIDAY)[0] == (
        "Mettre la date de 2 devoirs : « Devoir 1 », « Devoir 2 »"
    )
    assert [due for _, _, due in noted(owner)] == [FRIDAY, FRIDAY]


def test_another_homework_never_takes_the_date(owner: TestClient, chat: Chat) -> None:
    """Ni d'un autre cours, ni un examen, ni un autre titre : la carte ajoute, et nomme ceux qui
    attendent pour qu'il voie l'erreur."""
    chat.note(course="Maths")
    exam = chat.note(course="Maths", kind="examen", title="Devoir", due_on="2026-11-27")
    assert exam[0] == "Ajouter un examen : « Devoir »"
    assert (
        chat.note(course="Maths", title="TP 1", due_on=FRIDAY)[0] == "Ajouter un devoir : « TP 1 »"
    )
    assert chat.note(course="Chimie", due_on=FRIDAY)[0] == "Ajouter un devoir : « Devoir »"
    assert chat.note(due_on=FRIDAY) == [
        "Ajouter un devoir : « Devoir »",
        "Sans cours",
        FRIDAY_LINE,
        "Encore sans date : « Maths : Devoir »",
    ]
    assert [due for c, t, due in noted(owner) if (c, t) == ("Maths", "Devoir")] == [
        "2026-11-27",
        None,
    ]


def test_the_same_without_a_date_is_named_not_doubled(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", title="<b>DM</b>")
    said = chat.refusal(course="Maths", title="<b>DM</b>")
    assert "déjà noté, sans date" in said and "<b>" not in said
    assert len(opened(owner)) == 1


def test_two_cards_that_add_give_two_homeworks(owner: TestClient, chat: Chat) -> None:
    """« Un devoir de maths, et un autre pour vendredi » : chaque carte dit « Ajouter ». N'en noter
    qu'un en perdrait un sans le dire ; un devoir en trop se voit."""
    course(owner, "Maths")
    cards = chat.ask({"course": "Maths"}, {"course": "Maths", "due_on": FRIDAY})
    assert [card["summary"].split("\n")[0] for card in cards] == [
        "Ajouter un devoir : « Devoir »"
    ] * 2
    assert [confirm(owner, card) for card in cards] == [200, 200]
    assert noted(owner) == [("Maths", "Devoir", FRIDAY), ("Maths", "Devoir", None)]


def test_a_date_already_taken_is_refused_before_the_card(owner: TestClient, chat: Chat) -> None:
    maths = course(owner, "Maths")
    assessment(owner, maths, title="<b>DM</b>", due_on=FRIDAY)
    assessment(owner, maths, title="<b>DM</b>", due_on=None)
    said = chat.refusal(course="Maths", title="<b>DM</b>", due_on=FRIDAY)
    assert "existe déjà à cette date" in said and "<b>" not in said


@pytest.mark.parametrize("change", [{"title": "DM 4"}, {"course_id": None}])
def test_a_renamed_or_moved_homework_is_not_the_one_of_the_card(
    owner: TestClient, chat: Chat, change: dict[str, Any]
) -> None:
    chat.note(course="Maths", title="DM 3")
    card = chat.card(course="Maths", title="DM 3", due_on=FRIDAY)
    [found] = opened(owner)
    body = {"title": "DM 3", "course_id": found["course_id"], "due_on": None, **change}
    assert owner.put(f"{BASE}/assessments/{found['id']}", json=body).status_code == 200
    assert confirm(owner, card) != 200
    assert [due for _, _, due in noted(owner)] == [None]


def test_it_is_read_even_beyond_the_list_limit(
    owner: TestClient, conversation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La limite coupe d'abord ce qui n'a pas de date."""
    monkeypatch.setattr(planning, "MAX_LIST", 2)
    for n in range(4):
        assessment(owner, None, title=f"TP {n}", due_on=str(DAY + timedelta(days=n + 1)))
    assessment(owner, None, title="DM sans date", due_on=None)
    provider = use_model(owner, "D'accord.")
    send(owner, conversation, "J'ai quoi à faire aujourd'hui ?")
    assert any("DM sans date" in line for line in report_of(provider))
    for tool in (PLAN, LIST_TASKS):
        call = FakeReply("", tool_calls=((tool, {}),))
        provider = use_model(owner, call, "Voilà.")
        send(owner, conversation, "Lis mes tâches.")
        assert "DM sans date" in tool_result(provider).content


def test_a_card_never_changes_what_changed_meanwhile(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", title="DM 3")
    card = chat.card(course="Maths", title="DM 3", due_on=FRIDAY)
    [found] = opened(owner)
    body = {"title": "DM 3", "due_on": "2026-11-30"}
    url = f"{BASE}/assessments/{found['id']}"
    assert owner.put(url, json=body).status_code == 200
    assert confirm(owner, card) != 200
    assert noted(owner) == [("Maths", "DM 3", "2026-11-30")]


def test_a_past_date_is_refused_for_it_too(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", title="DM 3")
    assert "déjà passée" in chat.refusal(course="Maths", title="DM 3", due_on="2026-11-17")
    assert noted(owner) == [("Maths", "DM 3", None)]


def test_what_to_do_names_it_apart(owner: TestClient, conversation: str) -> None:
    soon = str(DAY + timedelta(days=1))
    for n in range(8):
        assessment(owner, None, title=f"Retard {n}", due_on=str(DAY - timedelta(days=n + 1)))
    assessment(owner, None, title="TP", due_on=soon)
    assessment(owner, None, title="DM sans date", due_on=None)

    provider = use_model(owner, "D'accord.")
    send(owner, conversation, "J'ai quoi à faire aujourd'hui ?")
    lines = report_of(provider)
    assert any("1 devoir ou examen sans date" in line for line in lines)
    [fact] = [line for line in lines if "Date à préciser" in line]
    assert "DM sans date" in fact

    def read(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        call = FakeReply("", tool_calls=((tool, arguments),))
        provider = use_model(owner, call, "Voilà.")
        send(owner, conversation, "Alors ?")
        return cast(dict[str, Any], json.loads(tool_result(provider).content))

    plan = read(PLAN, {})
    assert [t["tache"] for t in plan["date_a_preciser"]] == ["DM sans date"]
    first = read(LIST_TASKS, {})["taches"][0]
    assert (first["titre"], first["date_a_preciser"]) == ("DM sans date", True)


def test_the_page_gives_and_removes_the_date(owner: TestClient) -> None:
    maths = course(owner, "Maths")
    found = assessment(owner, maths, title="DM", due_on=None)
    assessment(owner, maths, title="TP", due_on=str(date(2026, 12, 1)))
    assert [a["title"] for a in opened(owner)] == ["TP", "DM"]
    url = f"{BASE}/assessments/{found['id']}"
    # La date absente est refusee : une page qui l'oublie ne l'efface pas.
    assert owner.put(url, json={"title": "DM"}).status_code == 422
    for due in (FRIDAY, None):
        answer = owner.put(url, json={"title": "DM", "due_on": due})
        assert (answer.status_code, answer.json()["due_on"]) == (200, due)
        assert ("Maths", "DM", due) in noted(owner)
    assert owner.post(f"{BASE}/assessments/{found['id']}/complete").status_code == 200
    assert uuid.UUID(done(owner)[0]["id"]) == uuid.UUID(found["id"])
