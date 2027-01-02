"""Ce qui est dicte attend sept jours (D-AR, ADR 0040) : quatre ajouts, controles au clic, une seule
carte vivante par devoir, la liste de Ma journee, et ce qui est efface.

Repere : mercredi 18 novembre 2026 a Ankara. L'expiration, elle, suit l'heure de la base.
"""

import asyncio
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

import pytest
import test_homework_without_date
from conftest import migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_academic_api import opened
from test_chat_tools import of, send, text_of, use_model
from test_homework_never_lost import ADD, set_now
from test_task_tools import confirm, owner_id, seed, tasks
from test_today import DAY, at

from lorakus.ai.testing import FakeReply
from lorakus.core.planning.service import InvalidTaskError, NewTask, add_task
from lorakus.core.tools import lasting
from lorakus.core.tools.lasting import LASTING_TTL, erase_expired
from lorakus.core.tools.runtime import CONFIRMATION_TTL, ToolRuntime
from lorakus.core.tools.spec import ToolError

pytestmark = pytest.mark.integration

conversation = test_homework_without_date.conversation
_assistant_owner = test_homework_without_date._assistant_owner
owner = test_homework_without_date.owner

LIST = "/api/v1/tools/confirmations"
TASK, PROJECT = "assistant__add_task", "projects__add_project"
REMIND, MEMORY = "assistant__set_reminder", "assistant__remember"
THURSDAY, FRIDAY, TUESDAY = "2026-11-19", "2026-11-20", "2026-11-24"
MATHS: dict[str, Any] = {"course": "Maths"}


class Talk:
    """Il ecrit un message, le modele demande des outils : les cartes, et le texte lu."""

    def __init__(self, client: TestClient, conversation: str) -> None:
        self.client, self.conversation = client, conversation
        self.text = ""

    def say(self, message: str, *wanted: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
        use_model(self.client, FakeReply("", tool_calls=wanted), "Voilà.")
        events = send(self.client, self.conversation, message)
        self.text = text_of(events)
        cards = of(events, "card")
        for card in cards:
            replaced = sql(
                "SELECT id FROM lorakus.core_tool_confirmations WHERE replaced_by = :id",
                id=card["confirmation_id"],
            )
            card["replaces"] = str(replaced[0][0]) if replaced else None
        return cards

    def homework(self, message: str, **arguments: Any) -> dict[str, Any]:
        [card] = self.say(message, (ADD, {**MATHS, **arguments}))
        return card


@pytest.fixture
def talk(owner: TestClient, conversation: str) -> Talk:
    return Talk(owner, conversation)


def lines(client: TestClient) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], client.get(LIST).json()["lines"])


def state(client: TestClient, conversation: str) -> dict[str, str]:
    """L'etat de chaque carte de la conversation."""
    found = client.get(f"/api/v1/assistant/conversations/{conversation}").json()
    return {
        action["confirmation_id"]: action["status"]
        for message in found["messages"]
        for action in message["actions"]
        if action["kind"] == "card"
    }


def sql(query: str, **values: Any) -> list[Any]:
    return list(asyncio.run(migrator_sql(query, values or None)))


def older(minutes: int = 11) -> None:
    """Toutes les cartes datent d'il y a un moment."""
    sql(
        "UPDATE lorakus.core_tool_confirmations SET created_at = created_at - :ago",
        ago=timedelta(minutes=minutes),
    )


def noted(client: TestClient) -> list[tuple[str, str | None, int | None]]:
    return [(a["title"], a["due_on"], a["estimate_minutes"]) for a in opened(client)]


def runtime(client: TestClient) -> tuple[ToolRuntime, uuid.UUID]:
    return cast(FastAPI, client.app).state.tools, owner_id()


# ------------------------------------------------------------------ combien de temps
def test_four_additions_wait_seven_days_and_nothing_else(owner: TestClient, talk: Talk) -> None:
    assert owner.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    started = datetime.now(UTC)
    cards = talk.say(
        "Note tout ça",
        (ADD, MATHS),
        (TASK, {"title": "Ranger"}),
        (PROJECT, {"name": "Site du club"}),
        (REMIND, {"text": "Appeler", "hour": "18:00", "day": "demain"}),
        (MEMORY, {"content": "Il révise le soir", "category": "habit"}),
    )
    waits = [datetime.fromisoformat(card["expires_at"]) - started for card in cards]
    near = timedelta(minutes=1)
    assert all(LASTING_TTL - near < wait < LASTING_TTL + near for wait in waits[:4])
    assert waits[4] < CONFIRMATION_TTL + near
    found = owner.get(LIST).json()
    assert [line["label"] for line in found["lines"]] == [
        "Appeler",
        "Site du club",
        "Ranger",
        "Maths : Devoir",
    ]
    assert (len(found["lines"]), found["more"]) == (4, 0)
    assert all(line["origin"] == f"conversation:{talk.conversation}" for line in found["lines"])


def test_a_card_confirmed_days_later(owner: TestClient, talk: Talk) -> None:
    card = talk.homework("J'ai un devoir de maths pour vendredi", due_on=FRIDAY)
    set_now(owner, at(9, 0, DAY + timedelta(days=1)))
    [line] = lines(owner)
    assert "Échéance : vendredi 20 novembre 2026 (demain)" in line["summary"]  # redit aujourd'hui
    # Dicte mercredi, ouvert apres l'echeance : le refuser serait le perdre.
    set_now(owner, at(9, 0, DAY + timedelta(days=4)))
    [line] = lines(owner)
    assert "(déjà passée)" in line["summary"] and line["problem"] is None
    assert confirm(owner, card) == 200
    assert noted(owner) == [("Devoir", FRIDAY, None)]
    assert lines(owner) == []


def test_an_exam_confirmed_its_own_day_has_no_session(owner: TestClient, talk: Talk) -> None:
    card = talk.homework("Contrôle de maths dans 9 jours", kind="examen", due_on="2026-11-27")
    assert "Révisions : 4 séances" in card["summary"]
    set_now(owner, at(7, 0, date(2026, 11, 27)))
    [line] = lines(owner)
    assert "Sans séance de révision : il est trop tard" in line["summary"]
    assert confirm(owner, card) == 200
    assert [t["title"] for t in tasks(owner)] == ["Maths : Examen"]


def test_two_projects_said_together_in_any_order(owner: TestClient, talk: Talk) -> None:
    """« SaaS » apres « SaaS vidéo » serait refuse avant la carte ; pas au clic."""
    assert owner.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    long, short = talk.say(
        "Deux projets", (PROJECT, {"name": "SaaS vidéo"}), (PROJECT, {"name": "SaaS"})
    )
    assert confirm(owner, long) == 200
    assert [line["problem"] for line in lines(owner)] == [None]
    assert confirm(owner, short) == 200


def test_a_task_already_added_since_is_refused(owner: TestClient, talk: Talk) -> None:
    [card] = talk.say("Ranger", (TASK, {"title": "Ranger"}))
    seed(lambda session, user: add_task(session, user, NewTask("ranger")))
    [line] = lines(owner)
    assert line["problem"] and "déjà" in line["problem"]
    assert confirm(owner, card) == 409
    assert [t["title"] for t in tasks(owner)] == ["ranger"]


# ------------------------------------------------------------------ l'heure passee d'un rappel
def test_a_reminder_past_its_hour_is_never_created(owner: TestClient, talk: Talk) -> None:
    [card] = talk.say(
        "Rappelle-moi d'appeler à 18 h", (REMIND, {"text": "Appeler Léa", "hour": "18:00"})
    )
    set_now(owner, at(18, 1, DAY))
    [line] = lines(owner)
    assert line["problem"] == "Cette heure est déjà passée."
    assert line["retimable"] and "Appeler Léa" in line["summary"]
    assert "déjà pass" not in line["summary"]  # dit une seule fois, par `problem`
    answer = owner.post(f"{LIST}/{card['confirmation_id']}")
    assert (answer.status_code, answer.json()["detail"]) == (409, "Cette heure est déjà passée.")
    assert sql("SELECT 1 FROM lorakus.core_signals") == []

    retime = f"{LIST}/{card['confirmation_id']}/retime"
    past = {"day": str(DAY), "hour": "17:00"}
    assert owner.post(retime, json=past).status_code == 409
    assert [line["problem"] for line in lines(owner)] == ["Cette heure est déjà passée."]  # la meme
    fresh = owner.post(retime, json={"day": str(DAY), "hour": "20:00"}).json()
    assert "Appeler Léa" in fresh["summary"] and "à 20:00" in fresh["summary"]
    [line] = lines(owner)
    assert (line["confirmation_id"], line["problem"]) == (fresh["confirmation_id"], None)
    assert line["origin"] == f"conversation:{talk.conversation}"
    assert sql("SELECT 1 FROM lorakus.core_signals") == []  # toujours rien sans son clic
    assert owner.post(retime, json={"day": str(DAY), "hour": "21:00"}).status_code == 409
    assert confirm(owner, fresh) == 200
    assert len(sql("SELECT 1 FROM lorakus.core_signals")) == 1


def test_only_a_reminder_changes_its_hour(owner: TestClient, talk: Talk) -> None:
    card = talk.homework("J'ai un devoir de maths")
    body = {"day": str(DAY), "hour": "20:00"}
    assert owner.post(f"{LIST}/{card['confirmation_id']}/retime", json=body).status_code == 409
    assert owner.post(f"{LIST}/{uuid.uuid4()}/retime", json=body).status_code == 409
    for wrong in ({"day": str(DAY), "hour": "25:00"}, {**body, "text": "autre"}):
        answer = owner.post(f"{LIST}/{card['confirmation_id']}/retime", json=wrong)
        assert answer.status_code == 422


# ------------------------------------------------------------------ une seule carte par devoir
@pytest.mark.parametrize(
    "said", ["C'est pour vendredi", "Le devoir de maths, c'est à rendre vendredi"]
)
def test_the_date_said_next_replaces_the_card(owner: TestClient, talk: Talk, said: str) -> None:
    """Meme avec des mots qui appellent d'habitude le rapport du Sergent (« devoir »)."""
    assert owner.put("/api/v1/modules/focus", json={"enabled": True}).status_code == 200
    first = talk.homework("J'ai un devoir de maths", estimate_minutes=120, weight=3)
    second = talk.homework(said, due_on=FRIDAY)
    assert second["replaces"] == first["confirmation_id"]
    assert "Remplace la carte sans date" in second["summary"]
    assert "Durée estimée : 2 h" in second["summary"]
    assert "Coefficient : 3" in second["summary"]
    assert state(owner, talk.conversation) == {
        first["confirmation_id"]: "replaced",
        second["confirmation_id"]: "pending",
    }
    assert [line["confirmation_id"] for line in lines(owner)] == [second["confirmation_id"]]
    answer = owner.post(f"{LIST}/{first['confirmation_id']}")
    assert answer.json()["detail"] == "Remplacée par une carte plus récente."
    [(arguments,)] = sql(
        "SELECT arguments FROM lorakus.core_tool_confirmations WHERE id = :id",
        id=first["confirmation_id"],
    )
    assert arguments == {}
    assert confirm(owner, second) == 200
    assert noted(owner) == [("Devoir", FRIDAY, 120)]


def test_a_correction_replaces_a_dated_card(owner: TestClient, talk: Talk) -> None:
    friday = talk.homework("J'ai un devoir de maths pour vendredi", due_on=FRIDAY)
    thursday = talk.homework("Non, jeudi", due_on=THURSDAY)
    assert thursday["replaces"] == friday["confirmation_id"]
    assert "Remplace la carte du vendredi 20 novembre 2026" in thursday["summary"]
    assert confirm(owner, thursday) == 200
    assert noted(owner) == [("Devoir", THURSDAY, None)]


@pytest.mark.parametrize(
    "message",
    [
        "J'ai un devoir de maths pour mardi",
        "Finalement le prof a donné un devoir de maths pour mardi",
        "Un autre pour mardi",
        "c'est quoi mon programme mardi",
        "C'est quoi mon programme demain ?",  # la date vient d'un texte lu ailleurs
    ],
)
@pytest.mark.parametrize("dated", [True, False])
def test_a_second_homework_never_hides_the_first(
    owner: TestClient, talk: Talk, message: str, dated: bool
) -> None:
    first = talk.homework("J'ai un devoir de maths", **({"due_on": FRIDAY} if dated else {}))
    second = talk.homework(message, due_on=TUESDAY)
    assert second["replaces"] is None
    when = "vendredi 20 novembre 2026" if dated else "à préciser"
    assert f"Aussi à confirmer : Maths : Devoir ({when})" in second["summary"]
    assert len(lines(owner)) == 2
    assert (confirm(owner, second), confirm(owner, first)) == (200, 200)
    assert len(noted(owner)) == 2


def test_a_date_alone_never_replaces_a_dated_card(owner: TestClient, talk: Talk) -> None:
    """« C'est pour mardi » parle peut-etre d'un second : sans correction, les deux restent."""
    talk.homework("J'ai un devoir de maths pour vendredi", due_on=FRIDAY)
    assert talk.homework("C'est pour mardi", due_on=TUESDAY)["replaces"] is None
    assert len(lines(owner)) == 2


def test_two_cards_of_one_answer_then_a_correction(owner: TestClient, talk: Talk) -> None:
    """« Un devoir, et un autre pour vendredi » : deux. « Non, jeudi » ne sait pas lequel."""
    talk.say(
        "Un devoir de maths, et un autre pour vendredi",
        (ADD, MATHS),
        (ADD, {**MATHS, "due_on": FRIDAY}),
    )
    assert len(lines(owner)) == 2
    assert talk.homework("Non, jeudi", due_on=THURSDAY)["replaces"] is None
    assert len(lines(owner)) == 3


def test_one_answer_never_replaces_its_own_card(owner: TestClient, talk: Talk) -> None:
    talk.homework("J'ai un devoir de chimie", course="Chimie")  # une carte : aucun rapport lu
    cards = talk.say("C'est pour vendredi", (ADD, MATHS), (ADD, {**MATHS, "due_on": FRIDAY}))
    assert [card["replaces"] for card in cards] == [None, None]


@pytest.mark.parametrize(
    "other",
    [
        {"course": "Chimie"},
        {"course": None},
        {"kind": "examen"},
        {"title": "TP 2"},
        {"count": 2},
    ],
)
def test_only_the_same_homework_is_replaced(
    owner: TestClient, talk: Talk, other: dict[str, Any]
) -> None:
    talk.homework("J'ai un devoir de maths")
    assert talk.homework("C'est pour vendredi", due_on=FRIDAY, **other)["replaces"] is None


def test_another_conversation_is_left_alone(owner: TestClient, talk: Talk) -> None:
    talk.homework("J'ai un devoir de maths")
    other = owner.post("/api/v1/assistant/conversations").json()["id"]
    card = Talk(owner, other).homework("C'est pour vendredi", due_on=FRIDAY)
    assert card["replaces"] is None and len(lines(owner)) == 2


def test_already_noted_the_date_goes_to_it(owner: TestClient, talk: Talk) -> None:
    first = talk.homework("J'ai un devoir de maths")
    assert confirm(owner, first) == 200
    second = talk.homework("C'est pour vendredi", due_on=FRIDAY)
    assert second["summary"].startswith("Mettre la date : « Devoir »")
    # Une correction vise le meme devoir : une seule carte pour lui.
    third = talk.homework("Non, jeudi", due_on=THURSDAY)
    assert third["replaces"] == second["confirmation_id"]
    assert confirm(owner, third) == 200
    assert noted(owner) == [("Devoir", THURSDAY, None)]


def test_refusing_the_new_card_notes_nothing(owner: TestClient, talk: Talk) -> None:
    first = talk.homework("J'ai un devoir de maths")
    second = talk.homework("C'est pour vendredi", due_on=FRIDAY)
    assert owner.post(f"{LIST}/{second['confirmation_id']}/cancel").status_code == 204
    assert lines(owner) == [] and confirm(owner, first) == 409
    assert noted(owner) == []


def test_a_card_that_cannot_be_made_leaves_the_first(owner: TestClient, talk: Talk) -> None:
    """Examen deja note ce jour-la : la nouvelle carte est refusee, tout est annule."""
    first = talk.homework("J'ai un devoir de maths", title="TP 2")
    course = owner.post("/api/v1/academic/courses", json={"name": "Maths"}).json()["id"]
    made = {"course_id": course, "kind": "assignment", "title": "TP 2", "due_on": FRIDAY}
    assert owner.post("/api/v1/academic/assessments", json=made).status_code == 201
    assert (
        talk.say("C'est pour vendredi", (ADD, {**MATHS, "title": "TP 2", "due_on": FRIDAY})) == []
    )
    assert state(owner, talk.conversation) == {first["confirmation_id"]: "pending"}


def test_said_again_later_it_comes_back_under_his_eyes(owner: TestClient, talk: Talk) -> None:
    first = talk.homework("J'ai un devoir de maths")
    assert talk.say("Ajoute mon devoir de maths", (ADD, MATHS)) == []  # elle est juste au-dessus
    assert talk.text.count("Déjà à confirmer : Maths : Devoir.") == 1  # un second se perdrait
    older()
    again = talk.homework("Ajoute mon devoir de maths")
    assert again["replaces"] == first["confirmation_id"]
    # Peut-etre un second devoir, dit deux jours plus tard avec les memes mots : la carte le dit.
    assert "Remplace la même carte" in again["summary"]
    assert "Si c'en est un autre, donne-lui un titre." in again["summary"]
    # Un vrai second, sans rien qui le distingue : dit par le code, meme si le modele a repondu.
    assert talk.say("J'ai un autre devoir de maths", (ADD, MATHS)) == []
    assert talk.text.startswith("Voilà.")
    assert "Déjà à confirmer : Maths : Devoir. Si c'en est un autre, donne-lui un titre." in (
        talk.text
    )


def test_another_one_already_noted_is_always_said(owner: TestClient, talk: Talk) -> None:
    assert confirm(owner, talk.homework("J'ai un devoir de maths")) == 200
    assert talk.say("J'ai un autre devoir de maths", (ADD, MATHS)) == []
    assert talk.text.startswith("Voilà.") and "il lui faut un titre" in talk.text


def test_which_one_is_always_asked(owner: TestClient, talk: Talk) -> None:
    """Deux attendent leur date : sans cette question, le troisieme serait perdu en silence."""
    assert confirm(owner, talk.homework("J'ai deux devoirs de maths", count=2)) == 200
    assert (
        talk.say("J'ai un devoir de maths pour vendredi", (ADD, {**MATHS, "due_on": FRIDAY})) == []
    )
    assert talk.text.startswith("Voilà.") and "C'est lequel ?" in talk.text


def test_a_refusal_is_not_settled_by_something_else(owner: TestClient, talk: Talk) -> None:
    """Le devoir est refuse (« C'est lequel ? »), puis l'examen du meme cours est propose au tour
    suivant : la question reste. Un titre donne au devoir, lui, y repond."""
    assert confirm(owner, talk.homework("J'ai deux devoirs de maths", count=2)) == 200
    homework = (ADD, {**MATHS, "due_on": FRIDAY})
    exam = (ADD, {**MATHS, "kind": "examen", "due_on": TUESDAY})
    asked = "J'ai un devoir de maths pour vendredi et un examen de maths mardi"
    for second, told in ((exam, True), ((ADD, {**homework[1], "title": "DM 3"}), False)):
        use_model(
            owner,
            FakeReply("", tool_calls=(homework,)),
            FakeReply("", tool_calls=(second,)),
            "Voilà.",
        )
        events = send(owner, talk.conversation, asked)
        assert len(of(events, "card")) == 1
        assert ("C'est lequel ?" in text_of(events)) is told


@pytest.mark.parametrize("decision", ["", "/cancel"])
def test_the_one_he_just_decided_is_the_one_he_corrects(
    owner: TestClient, talk: Talk, decision: str
) -> None:
    """Maths mardi attend ; il decide celui de jeudi, puis « non, vendredi » : c'est celui-la."""
    tuesday = talk.homework("J'ai un devoir de maths pour mardi", due_on=TUESDAY)
    thursday = talk.homework("Et un autre pour jeudi", due_on=THURSDAY)
    assert owner.post(f"{LIST}/{thursday['confirmation_id']}{decision}").status_code < 300
    card = talk.homework("Non, vendredi", due_on=FRIDAY)
    assert card["replaces"] is None and "Aussi à confirmer" in card["summary"]
    assert tuesday["confirmation_id"] in {line["confirmation_id"] for line in lines(owner)}
    assert owner.post(f"{LIST}/{card['confirmation_id']}/cancel").status_code == 204
    named = talk.homework("Non, les maths c'est vendredi", due_on=FRIDAY)
    assert named["replaces"] == tuesday["confirmation_id"]  # il la nomme, et la carte l'ecrit


@pytest.mark.parametrize("first", [None, THURSDAY])
def test_nothing_is_replaced_once_a_text_was_read(
    owner: TestClient, talk: Talk, first: str | None
) -> None:
    """« Non, vendredi » : il corrige, ou il veut lire vendredi ? Le modele vient de lire un texte
    que quelqu'un d'autre a pu ecrire : sa carte reste."""
    old = talk.homework("J'ai un devoir de maths", due_on=first)
    wanted = (ADD, {**MATHS, "due_on": FRIDAY})
    [card] = talk.say("Non, vendredi", ("assistant__list_tasks", {}), wanted)
    assert card["replaces"] is None and "Aussi à confirmer" in card["summary"]
    assert old["confirmation_id"] in {line["confirmation_id"] for line in lines(owner)}


def test_a_refusal_always_says_what_was_refused(
    owner: TestClient, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("lorakus.core.tools.runtime.MAX_LASTING", 0)
    talk.say("Note tout ça", (TASK, {"title": "Ranger"}), (ADD, {**MATHS, "title": "DM 3"}))
    assert "« Ranger »" in talk.text and "« DM 3 » (Maths)" in talk.text


def test_a_recent_card_already_decided_hides_nothing(owner: TestClient, talk: Talk) -> None:
    talk.homework("J'ai un devoir de maths")
    sql("UPDATE lorakus.asst_messages SET created_at = created_at - interval '2 days'")
    [recent] = talk.say("Ranger", (TASK, {"title": "Ranger"}))
    assert confirm(owner, recent) == 200
    use_model(
        owner,
        "Voici la carte à confirmer.",
        FakeReply("", tool_calls=((ADD, {"course": "Physique"}),)),
    )
    events = send(owner, talk.conversation, "J'ai un TP de physique pour vendredi")
    assert len(of(events, "card")) == 1


def test_one_failing_card_never_hides_the_others(
    owner: TestClient, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un module devenu plus strict refuse une carte deja ecrite, avec sa propre erreur."""
    talk.homework("J'ai un devoir de maths")
    talk.say("Ranger", (TASK, {"title": "Ranger"}))

    def strict(*_: object) -> str:
        raise InvalidTaskError("trop long")

    monkeypatch.setattr("lorakus_modules.assistant.task_tools.clean_line", strict)
    assert sorted(line["problem"] is None for line in lines(owner)) == [False, True]


def test_the_hour_of_another_waiting_reminder_is_refused(owner: TestClient, talk: Talk) -> None:
    reminder = {"text": "Appeler", "hour": "20:00", "day": "demain"}
    [past] = talk.say("Rappelle-moi", (REMIND, {"text": "Appeler", "hour": "18:00"}))
    talk.say("Rappelle-moi demain", (REMIND, reminder))
    set_now(owner, at(19))
    tomorrow = str(DAY + timedelta(days=1))
    answer = owner.post(
        f"{LIST}/{past['confirmation_id']}/retime", json={"day": tomorrow, "hour": "20:00"}
    )
    assert answer.status_code == 409 and "attend déjà" in answer.json()["detail"]
    assert len(lines(owner)) == 2


def test_an_old_card_never_hides_a_promised_one(owner: TestClient, talk: Talk) -> None:
    talk.homework("J'ai un devoir de maths")
    sql("UPDATE lorakus.asst_messages SET created_at = created_at - interval '2 days'")
    use_model(
        owner,
        "Voici la carte à confirmer.",
        FakeReply("", tool_calls=((ADD, {"course": "Physique"}),)),
    )
    events = send(owner, talk.conversation, "J'ai un TP de physique pour vendredi")
    assert len(of(events, "card")) == 1  # la relance l'a faite


# ------------------------------------------------------------------ en meme temps
def test_two_answers_at_once_leave_one_living_card(owner: TestClient, talk: Talk) -> None:
    first = talk.homework("J'ai un devoir de maths")
    tools, user = runtime(owner)
    origin = f"conversation:{talk.conversation}"

    async def both() -> list[Any]:
        return await asyncio.gather(
            *(
                tools.call(
                    user,
                    "academic.add_assessment",
                    {**MATHS, "due_on": day},
                    origin=origin,
                    said=f"non, {word}",
                )
                for day, word in ((THURSDAY, "jeudi"), (FRIDAY, "vendredi"))
            )
        )

    made = asyncio.run(both())
    [alive] = lines(owner)
    replaced = {str(result.replaces) for result in made}
    assert first["confirmation_id"] in replaced
    assert len(replaced | {alive["confirmation_id"]}) == 3  # une chaine : A, puis B, puis C


def test_confirming_the_old_card_while_the_new_one_is_made(owner: TestClient, talk: Talk) -> None:
    """Quel que soit le premier servi : un seul devoir."""
    first = talk.homework("J'ai un devoir de maths")
    tools, user = runtime(owner)

    async def both() -> list[Any]:
        done = await asyncio.gather(
            tools.confirm(user, uuid.UUID(first["confirmation_id"])),
            tools.call(
                user,
                "academic.add_assessment",
                {**MATHS, "due_on": FRIDAY},
                origin=f"conversation:{talk.conversation}",
                said="c'est pour vendredi",
            ),
            return_exceptions=True,
        )
        return list(done)

    clicked, made = asyncio.run(both())
    assert not isinstance(made, BaseException)
    assert isinstance(clicked, ToolError) == (made.replaces is not None)
    assert confirm(owner, {"confirmation_id": str(made.confirmation_id)}) == 200
    assert noted(owner) == [("Devoir", FRIDAY, None)]


def test_a_busy_lock_refuses_one_card_and_says_it(
    owner: TestClient, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import text as raw

    async def busy(session: Any, *_: Any) -> None:
        await session.execute(raw("DO $$ BEGIN RAISE lock_not_available; END $$"))

    monkeypatch.setattr(lasting, "lock_origin", busy)
    assert talk.say("J'ai un devoir de maths", (ADD, MATHS)) == []
    assert "Je n'ai pas pu préparer cette carte : redemande-la dans un instant." in talk.text


# ------------------------------------------------------------------ bornes, droits, effacement
def test_beyond_a_hundred_it_is_said(
    owner: TestClient, talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("lorakus.core.tools.runtime.MAX_LASTING", 2)
    talk.say("Note", (ADD, MATHS), (TASK, {"title": "Ranger"}))
    assert talk.say("Et courir", (TASK, {"title": "Courir"})) == []
    assert "attendent déjà ta confirmation" in talk.text
    # Un remplacement n'en ajoute pas, et le reste du chat n'est pas bloque.
    assert talk.homework("C'est pour vendredi", due_on=FRIDAY)["replaces"] is not None
    memory = (MEMORY, {"content": "Il court le soir", "category": "habit"})
    assert len(talk.say("Retiens", memory)) == 1


def test_the_list_is_his_alone_and_follows_the_modules(owner: TestClient, talk: Talk) -> None:
    talk.homework("J'ai un devoir de maths")
    tools, _ = runtime(owner)
    assert asyncio.run(tools.waiting(uuid.uuid4())).lines == []
    owner.put("/api/v1/modules/academic", json={"enabled": False})
    assert owner.get(LIST).json() == {"lines": [], "more": 0}
    owner.put("/api/v1/modules/academic", json={"enabled": True})
    assert len(lines(owner)) == 1
    owner.cookies.clear()
    assert owner.get(LIST).status_code == 401


def test_a_long_list_is_shown_by_fifteen(owner: TestClient, talk: Talk) -> None:
    for start in (0, 8):
        talk.say("Note", *((TASK, {"title": f"Tâche {start + n}"}) for n in range(8)))
    found = owner.get(LIST).json()
    assert (len(found["lines"]), found["more"]) == (15, 1)
    ids = [line["confirmation_id"] for line in found["lines"]]
    decided = owner.post(f"{LIST}/decide", json={"confirm": ids}).json()
    assert {line["status"] for line in decided} == {"confirmed"}
    assert len(lines(owner)) == 1


# Ce que cette version ecrit en base, tel quel. Un deploiement ne vide pas les cartes : s'il faut
# changer ces lignes, les cartes deja la ne se liront plus. Ajouter un champ avec un defaut.
FROZEN = {
    "academic.add_assessment": {
        "course": "Maths",
        "kind": "devoir",
        "title": "DM 3",
        "count": 1,
        "due_on": "2026-11-20",
        "weight": None,
        "estimate_minutes": 120,
        "estimate_by": "utilisateur",
        "titles": ["DM 3"],
        "waiting": [],
        "sessions": [],
    },
    "assistant.add_task": {
        "title": "Ranger",
        "due_on": None,
        "estimate_minutes": None,
        "priority": "normale",
    },
    "projects.add_project": {"name": "Site du club", "description": None, "tasks": ["Écrire"]},
    "assistant.set_reminder": {
        "text": "Appeler",
        "hour": "20:00",
        "day": None,
        "date": "18/11/2026",
        "in_days": None,
        "in_minutes": None,
    },
}


def stored(tool: str, arguments: dict[str, Any]) -> str:
    [(found,)] = sql(
        "INSERT INTO lorakus.core_tool_confirmations (id, user_id, tool, arguments, expires_at) "
        "VALUES (gen_random_uuid(), :user, :tool, CAST(:arguments AS jsonb), "
        "now() + interval '1 day') RETURNING id",
        user=owner_id(),
        tool=tool,
        arguments=json.dumps(arguments),
    )
    return str(found)


@pytest.mark.parametrize("tool", sorted(FROZEN))
def test_cards_written_before_a_deployment_still_confirm(owner: TestClient, tool: str) -> None:
    assert owner.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    card = stored(tool, FROZEN[tool])
    [line] = lines(owner)
    assert (line["confirmation_id"], line["problem"]) == (card, None)
    assert confirm(owner, {"confirmation_id": card}) == 200


def test_this_version_writes_exactly_these_arguments(owner: TestClient, talk: Talk) -> None:
    assert owner.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    homework = {"course": "Maths", "title": "DM 3", "due_on": FRIDAY, "estimate_minutes": 120}
    talk.say(
        "Note tout ça",
        (ADD, homework),
        (TASK, {"title": "Ranger"}),
        (PROJECT, {"name": "Site du club", "tasks": ["Écrire"]}),
        (REMIND, {"text": "Appeler", "hour": "20:00"}),
    )
    assert dict(sql("SELECT tool, arguments FROM lorakus.core_tool_confirmations")) == FROZEN


def test_a_card_nobody_can_read_is_shown_not_hidden(owner: TestClient, talk: Talk) -> None:
    talk.homework("J'ai un devoir de maths")
    card = stored("assistant.add_task", {"ancien": 1})
    found = owner.get(LIST).json()
    assert len(found["lines"]) == 2
    [line] = [line for line in found["lines"] if line["confirmation_id"] == card]
    assert line["problem"] and not line["retimable"] and "ancien" not in json.dumps(line)
    assert owner.post(f"{LIST}/{card}/cancel").status_code == 204
    assert len(lines(owner)) == 1


def test_the_same_reminder_twice_says_why(owner: TestClient, talk: Talk) -> None:
    wanted = (REMIND, {"text": "Appeler", "hour": "18:00"})
    [first] = talk.say("Rappelle-moi", wanted)
    other = owner.post("/api/v1/assistant/conversations").json()["id"]
    Talk(owner, other).say("Rappelle-moi", wanted)
    assert confirm(owner, first) == 200
    [line] = lines(owner)
    assert line["problem"] == "Ce rappel existe déjà, à la même heure."
    assert not line["retimable"]  # son heure n'est pas passee : rien a changer


def test_only_a_past_reminder_changes_its_hour(owner: TestClient, talk: Talk) -> None:
    [card] = talk.say("Rappelle-moi", (REMIND, {"text": "Appeler", "hour": "18:00"}))
    path = f"{LIST}/{card['confirmation_id']}/retime"
    assert owner.post(path, json={"day": str(DAY), "hour": "20:00"}).status_code == 409
    assert owner.post(path, json={"day": "1999-12-31", "hour": "20:00"}).status_code == 422


def test_deleting_the_conversation_takes_its_cards(owner: TestClient, talk: Talk) -> None:
    card = talk.homework("J'ai un devoir de maths")
    path = f"/api/v1/assistant/conversations/{talk.conversation}"
    assert owner.delete(path).status_code == 204
    assert lines(owner) == [] and confirm(owner, card) == 409
    assert sql("SELECT arguments FROM lorakus.core_tool_confirmations") == [({},)]


def test_an_answer_still_running_makes_no_card_after_the_deletion(
    owner: TestClient, talk: Talk
) -> None:
    from functools import partial

    from lorakus_modules.assistant.service import _hold_conversation

    tools, user = runtime(owner)
    hold = partial(_hold_conversation, uuid.UUID(talk.conversation))
    assert owner.delete(f"/api/v1/assistant/conversations/{talk.conversation}").status_code == 204
    with pytest.raises(ToolError, match="n'existe plus"):
        asyncio.run(
            tools.call(user, "assistant.add_task", {"title": "Ranger"}, origin="x", hold=hold)
        )
    assert sql("SELECT 1 FROM lorakus.core_tool_confirmations") == []


def test_an_expired_card_forgets_what_it_asked_an_hour_later(owner: TestClient, talk: Talk) -> None:
    talk.say("Note", (ADD, MATHS), (TASK, {"title": "Ranger"}), (TASK, {"title": "Courir"}))
    database = cast(FastAPI, owner.app).state.database
    for title, ago in (("Ranger", 59), ("Courir", 61)):
        sql(
            "UPDATE lorakus.core_tool_confirmations SET expires_at = now() - :ago "
            "WHERE arguments->>'title' = :title",
            ago=timedelta(minutes=ago),
            title=title,
        )
    assert asyncio.run(erase_expired(database)) == 1
    assert asyncio.run(erase_expired(database)) == 0
    left = sql("SELECT arguments->>'title' FROM lorakus.core_tool_confirmations")
    assert sorted(left, key=str) == [("Ranger",), (None,), (None,)]  # le devoir n'a pas de titre
    assert [line["label"] for line in lines(owner)] == ["Maths : Devoir"]


def test_my_data_says_what_waits(owner: TestClient, talk: Talk) -> None:
    talk.say("Note", (TASK, {"title": "Ranger"}))
    exported = cast(FastAPI, owner.app).state.data_export
    user = asyncio.run(_current(owner))
    [line] = asyncio.run(exported.export(user))["to_confirm"]
    assert (line["tool"], line["arguments"]["title"]) == ("assistant.add_task", "Ranger")
    assert "id" not in line


async def _current(client: TestClient) -> Any:
    identity = cast(FastAPI, client.app).state.identity
    return await identity.authenticate(client.cookies["__Host-lorakus_session"])
