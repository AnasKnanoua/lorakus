"""Un devoir dicte, confirme, puis demande deux jours apres : il est dit en premier.

Plainte d'Anas, le 2027-01-02. A « j'ai quoi a faire aujourd'hui », Lorakus parlait de ses projets
et pas du devoir du soir. Le parcours entier par le chat, avec ce qui le cachait : des projets, de
vieux retards, des cours, et l'apostrophe courbe du telephone, que le routage ne lisait pas.

Repere : mercredi 18 novembre 2026 a Ankara. Le modele est un faux scripte : ces tests prouvent ce
qu'il LIT, pas ce qu'il repond.
"""

import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_chat_tools import of, requests, send, use_model
from test_day_planning import PLAN, tool_result
from test_task_tools import LIST, confirm, fix_clock, seed, set_timezone
from test_today import DAY, at, fix_now, today

from lorakus.ai.testing import FakeReply
from lorakus.core.planning.service import AgendaItem, ModuleAgenda, NewTask, add_task
from lorakus_modules.projects.service import add_project

pytestmark = pytest.mark.integration

conversation = test_chat_tools.conversation
ADD = "academic__add_assessment"
SAID = DAY - timedelta(days=2)  # lundi : il le dicte
TITLE = "Maths : DM 3"


def set_now(client: TestClient, now: datetime) -> None:
    """La meme heure partout : page, outils, specialistes."""
    fix_now(client, now)
    fix_clock(client, now)
    cast(FastAPI, client.app).state.agents.clock = lambda: now


@pytest.fixture
def owner(request: pytest.FixtureRequest) -> TestClient:
    client = cast(TestClient, request.getfixturevalue("_assistant_owner"))
    for module in ("focus", "academic", "projects"):
        assert client.put(f"/api/v1/modules/{module}", json={"enabled": True}).status_code == 200
    set_timezone(client, "Europe/Istanbul")
    set_now(client, at(20, 0, SAID))
    return client


_assistant_owner = test_chat_tools.owner


def dictate(client: TestClient, conversation: str, course: str | None, due: date = DAY) -> None:
    """Il le dit, la carte s'affiche, il la confirme."""
    arguments = {"kind": "devoir", "title": "DM 3", "due_on": due.isoformat()}
    if course is not None:
        arguments["course"] = course
    use_model(client, FakeReply("", tool_calls=((ADD, arguments),)), "Confirme ci-dessous.")
    [card] = of(send(client, conversation, "J'ai un DM pour mercredi soir"), "card")
    assert today(client)["upcoming"] == []  # rien avant son geste
    assert confirm(client, card) == 200


async def _busy(session: Any, user: uuid.UUID) -> None:
    """Ce qui le cachait : quatre projets, trois vieux retards et une journee de cours."""
    for n in range(4):
        await add_project(
            session, user, f"Projet {n}", tasks=[f"Étape numéro {k} du projet" for k in range(6)]
        )
    for n in range(3):
        await add_task(session, user, NewTask(f"Vieux retard {n}", DAY - timedelta(days=5 + n)))
    lessons = [
        AgendaItem("a", "Cours A", at(8), at(12)),
        AgendaItem("b", "Cours B", at(13), at(18)),
    ]
    await ModuleAgenda("calendars").replace_source(session, user, "cours", lessons)


def report_of(provider: Any) -> list[str]:
    system = requests(provider)[0].system
    assert "<rapports>" in system, "aucun spécialiste consulté"
    return cast(list[str], system.split("<rapports>\n")[1].split("\n</rapports>")[0].split("\n"))


@pytest.mark.parametrize("hour", [6, 14, 19, 22])
@pytest.mark.parametrize("course", ["Maths", None])
def test_homework_said_two_days_ago_is_the_first_thing_told(
    owner: TestClient, conversation: str, hour: int, course: str | None
) -> None:
    dictate(owner, conversation, course)
    seed(_busy)
    set_now(owner, at(hour))
    title = TITLE if course else "DM 3"
    for question in (
        "J\u2019ai quoi à faire aujourd\u2019hui ?",
        "j'ai quoi à faire",
        "Mes devoirs ?",
    ):
        provider = use_model(owner, "D'accord.")
        fresh = str(owner.post("/api/v1/assistant/conversations").json()["id"])
        send(owner, fresh, question)
        summary, first, *_ = report_of(provider)
        assert f"Pour aujourd'hui : « {title} ». " in summary
        assert first == (
            f"  - Pour aujourd'hui, mercredi 18 novembre 2026 : {title} "
            f"(mesuré, source : Devoir ou examen « {title} »)"
        )
    # La page et le plan disent la meme chose : lui d'abord, avant les vieux retards.
    assert today(owner)["plan"][0]["task"]["title"] == title


def test_the_same_promise_holds_without_the_report(owner: TestClient, conversation: str) -> None:
    """Sergent desactive, et 28 taches ouvertes : l'outil etait refuse en entier (« trop
    volumineux »), et le modele ne savait plus rien de la journee."""
    dictate(owner, conversation, "Maths")
    seed(_busy)
    assert owner.put("/api/v1/modules/focus", json={"enabled": False}).status_code == 200
    set_now(owner, at(14))

    def read(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        provider = use_model(owner, FakeReply("", tool_calls=((tool, arguments),)), "Voilà.")
        send(owner, conversation, "J'ai quoi à faire ?")
        result = tool_result(provider)
        assert not result.is_error, result.content
        return cast(dict[str, Any], json.loads(result.content))

    plan = read(PLAN, {})
    [due] = plan["a_rendre"]
    assert (due["tache"], due["echeance"], due["module"]) == (
        TITLE,
        "mercredi 18 novembre 2026 (aujourd'hui)",
        "academic",
    )
    assert list(plan)[:3] == ["jour", "maintenant", "a_rendre"]
    assert plan["plan"][0]["tache"] == TITLE
    # Ce qui ne tient pas est compte, liste par liste.
    shown = len(plan["plus_tard"]) + len({b["id"] for b in plan["plan"]})
    assert plan["non_montres"]["plus_tard"] + shown == 28
    # Pour demain, ce qui est a rendre aujourd'hui compte encore.
    assert [t["echeance"] for t in read(PLAN, {"day": "demain"})["a_rendre"]] == [due["echeance"]]

    listed = read(LIST, {})
    assert listed["taches"][0]["titre"] == TITLE  # avant les vieux retards
    assert len(listed["taches"]) + listed.get("non_montres", {}).get("taches", 0) == 28


@pytest.mark.parametrize("letter", ["é", "ش", "😀", '"'])
def test_no_title_can_hide_what_is_due_tonight(
    owner: TestClient, conversation: str, letter: str
) -> None:
    """Le plan de demain, l'alerte et la proposition citent des titres : tres longs, ils prenaient
    la place du devoir, puis l'outil etait refuse en entier."""
    dictate(owner, conversation, "Maths")

    async def _long(session: Any, user: uuid.UUID) -> None:
        for n in range(16):
            title = f"{n} {letter * 190}"
            await add_task(session, user, NewTask(title, DAY + timedelta(days=1), 60))
        evening = [AgendaItem("a", letter * 190, at(20), at(23, 59))]
        await ModuleAgenda("calendars").replace_source(session, user, "soir", evening)

    seed(_long)
    set_now(owner, at(20))
    provider = use_model(owner, FakeReply("", tool_calls=((PLAN, {}),)), "Voilà.")
    send(owner, conversation, "J'ai quoi à faire ?")
    result = tool_result(provider)
    assert not result.is_error, result.content
    plan = json.loads(result.content)
    assert [t["tache"] for t in plan["a_rendre"]] == [TITLE]
    assert "demain" in plan and "alerte" in plan


def test_once_finished_it_is_no_longer_said(owner: TestClient, conversation: str) -> None:
    dictate(owner, conversation, "Maths")
    set_now(owner, at(14))
    [item] = today(owner)["upcoming"]
    done = owner.post(f"/api/v1/planning/tasks/{item['id']}/complete", json={})
    assert done.status_code in (200, 204), done.text
    provider = use_model(owner, "Rien.")
    send(owner, conversation, "J'ai quoi à faire ?")
    assert TITLE not in "".join(report_of(provider))
