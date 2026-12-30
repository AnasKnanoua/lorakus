"""Remettre a faire ce qui a ete termine par erreur (D-AH).

La tache et les etapes terminees avec elle redeviennent a faire, son module suit, son rappel
revient sans seconde notification. Sur PostgreSQL, en lorakus_app (RLS), horloge fixe. Repere :
lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
import json
import uuid
from datetime import datetime, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
from conftest import migrator_sql
from fastapi.testclient import TestClient
from test_academic_api import deliver_events
from test_chat_tools import of, requests, send, use_model
from test_notification_arrival import other
from test_projects import at as project_time
from test_signals import (
    MONDAY,
    THURSDAY,
    TUESDAY,
    WEDNESDAY,
    FakePusher,
    add_device,
    at,
    cards,
    dispatch,
    owner,
    run,
    sergent,
    signals,
    task,
    vapid,
    watch,
)
from test_task_tools import confirm, fix_clock, owner_id, seed

from lorakus.ai.testing import FakeReply
from lorakus.core.planning import service as planning
from lorakus.core.planning.service import (
    ModuleTasks,
    NewTask,
    TaskNotFoundError,
    TaskStateError,
    add_task,
    complete_task,
    get_task,
    reopen_task,
)
from lorakus.core.signals.webpush import VapidKeys
from lorakus.db.database import Database
from lorakus_modules.academic.models import Assessment
from lorakus_modules.academic.service import on_task_completed as on_assessment_completed
from lorakus_modules.projects.models import Project, ProjectTask
from lorakus_modules.projects.service import (
    on_task_completed,
    on_task_reopened,
    reopen_project_task,
)

pytestmark = pytest.mark.integration
__all__ = ["other", "owner", "sergent", "vapid"]
conversation = test_chat_tools.conversation

PROJECTS = "/api/v1/projects"
ACADEMIC = "/api/v1/academic"
LIST = "assistant__list_tasks"
REOPEN = "assistant__reopen_task"


def finish(client: TestClient, ident: object, minutes: int | None = None) -> None:
    body = None if minutes is None else {"actual_minutes": minutes}
    done = client.post(f"/api/v1/planning/tasks/{ident}/complete", json=body)
    assert done.status_code == 204, done.text


def reopen(client: TestClient, ident: object) -> Any:
    return client.post(f"/api/v1/planning/tasks/{ident}/reopen")


def states() -> dict[str, tuple[Any, ...]]:
    rows = asyncio.run(
        migrator_sql(
            "SELECT title, status, completed_at IS NULL, actual_minutes FROM lorakus.core_tasks"
        )
    )
    return {str(title): tuple(rest) for title, *rest in rows}


def count(sql: str) -> int:
    [(found,)] = asyncio.run(migrator_sql(sql))
    return cast(int, found)


def events() -> int:
    return count(
        "SELECT count(*) FROM lorakus.core_outbox WHERE event_type = 'planning.task_reopened'"
    )


def step(parent: uuid.UUID, title: str) -> uuid.UUID:
    async def make(session: Any, user: uuid.UUID) -> uuid.UUID:
        return (await add_task(session, user, NewTask(title, parent_id=parent))).id

    return seed(make)


def done_at(ident: uuid.UUID, moment: Any) -> None:
    async def make(session: Any, user: uuid.UUID) -> None:
        await complete_task(session, user, ident, moment)

    seed(make)


def project_step(client: TestClient, title: str = "README", **more: Any) -> tuple[Any, Any, str]:
    """Un projet et son etape : (projet, etape, tache du planning)."""
    assert client.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    project_time(client, at(8))
    made = client.post(f"{PROJECTS}/projects", json={"name": "Lorakus"}).json()
    body = client.post(f"{PROJECTS}/projects/{made['id']}/tasks", json={"title": title, **more})
    [line] = body.json()["tasks"]

    async def find(session: Any, _: uuid.UUID) -> str:
        found = await ModuleTasks("projects").get(session, line["id"])
        assert found is not None
        return str(found.id)

    return made, line, seed(find)


def projects(client: TestClient, state: str = "active") -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], client.get(f"{PROJECTS}/projects?state={state}").json())


# -------------------------------------------------------------------- la tache
def test_a_session_is_required(api: TestClient) -> None:
    assert reopen(api, uuid.uuid4()).status_code == 401


def test_a_finished_task_is_to_do_again_and_the_time_spent_is_forgotten(owner: TestClient) -> None:
    ident = task("Exposé", THURSDAY, 60)
    finish(owner, ident, 45)
    assert states() == {"Exposé": ("done", False, 45)}
    assert reopen(owner, ident).status_code == 204
    assert states() == {"Exposé": ("open", True, None)}
    assert reopen(owner, ident).status_code == 204  # rejoue : rien de plus
    assert events() == 0  # tache personnelle : personne a prevenir
    audits = "SELECT count(*) FROM lorakus.core_audit_events WHERE action = 'planning.task_reopen'"
    assert count(audits) == 1
    assert reopen(owner, uuid.uuid4()).status_code == 404


def test_only_the_steps_finished_with_the_task_come_back(owner: TestClient) -> None:
    ident = task("Exposé", THURSDAY)
    first, _ = step(ident, "Plan"), step(ident, "Diapos")
    done_at(first, at(8))
    done_at(ident, at(9))
    assert {s for s, *_ in states().values()} == {"done"}
    assert reopen(owner, ident).status_code == 204
    assert {title: s for title, (s, *_) in states().items()} == {
        "Exposé": "open",
        "Plan": "done",  # vraiment finie, avant
        "Diapos": "open",
    }


def test_a_step_never_comes_back_alone_under_a_finished_task(owner: TestClient) -> None:
    ident = task("Exposé", THURSDAY)
    first = step(ident, "Plan")
    done_at(first, at(8))
    assert reopen(owner, first).status_code == 204  # sa tache est encore a faire
    done_at(first, at(8, 10))
    done_at(ident, at(9))
    refused = reopen(owner, first)
    assert refused.status_code == 422 and "d'abord la tâche" in refused.json()["detail"]
    assert {s for s, *_ in states().values()} == {"done"}


def test_a_task_created_again_meanwhile_is_not_doubled(owner: TestClient) -> None:
    ident = task("Exposé", THURSDAY)
    finish(owner, ident)
    task("exposé", THURSDAY)
    refused = reopen(owner, ident)
    assert refused.status_code == 422
    assert refused.json()["detail"] == "La même tâche est déjà à faire."
    assert states()["Exposé"][0] == "done"


def test_the_limit_of_open_tasks_counts_the_steps(
    owner: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ident = task("Exposé", THURSDAY)
    step(ident, "Plan")
    finish(owner, ident)
    task("Autre", THURSDAY)
    monkeypatch.setattr(planning, "MAX_OPEN_TASKS", 2)
    refused = reopen(owner, ident)
    assert refused.status_code == 422 and "2 tâches ouvertes au plus" in refused.json()["detail"]
    monkeypatch.setattr(planning, "MAX_OPEN_TASKS", 3)
    assert reopen(owner, ident).status_code == 204


def test_another_account_cannot_reopen_it(owner: TestClient, other: TestClient) -> None:
    ident = task("Exposé", THURSDAY)
    finish(owner, ident)
    assert reopen(other, ident).status_code == 404
    [(stranger,)] = asyncio.run(
        migrator_sql("SELECT id FROM lorakus.core_users WHERE id <> :me", {"me": owner_id()})
    )

    async def try_it(db: Database) -> None:
        async with db.transaction(cast(uuid.UUID, stranger)) as session:
            with pytest.raises(TaskNotFoundError):
                await reopen_task(session, cast(uuid.UUID, stranger), ident)

    run(try_it)
    assert states()["Exposé"][0] == "done"


def test_finishing_the_task_while_a_step_comes_back_leaves_no_orphan(owner: TestClient) -> None:
    """La tache est verrouillee d'abord : sa fin attend, puis termine aussi l'etape rouverte."""
    ident = task("Exposé", THURSDAY)
    first = step(ident, "Plan")
    done_at(first, at(8))
    user = owner_id()

    async def overlap(db: Database) -> None:
        async def end() -> None:
            async with db.transaction(user) as session:
                await complete_task(session, user, ident, at(9))

        async with db.transaction(user) as reopening:
            await reopen_task(reopening, user, first)
            ending = asyncio.create_task(end())
            await asyncio.sleep(0.3)
            assert not ending.done()
        await asyncio.wait_for(ending, 5)

    run(overlap)
    assert {s for s, *_ in states().values()} == {"done"}


# ------------------------------------------------------------- le rappel revient
def reminded(client: TestClient) -> uuid.UUID:
    ident = task("Exposé", THURSDAY)
    watch(at(8))
    dispatch(at(8, 1), None)
    assert len(cards(client, at(8, 2))) == 1
    return ident


def test_undone_at_once_the_card_never_left(owner: TestClient) -> None:
    ident = reminded(owner)
    finish(owner, ident)
    assert cards(owner, at(8, 3)) == []
    assert reopen(owner, ident).status_code == 204
    assert len(cards(owner, at(8, 3))) == 1


def test_later_the_reminder_comes_back_and_still_notifies(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Sans cela, une tache terminee par erreur puis rouverte n'aurait plus jamais de rappel."""
    add_device(owner)
    ident = reminded(owner)
    finish(owner, ident)
    assert watch(at(8, 10))["withdrawn"] == 1
    assert reopen(owner, ident).status_code == 204
    assert cards(owner, at(8, 11)) == []
    assert watch(at(8, 20))["emitted"] == 1
    assert watch(at(8, 30))["emitted"] == 0
    assert len(cards(owner, at(8, 31))) == 1
    pusher = FakePusher()
    for hour in range(9, 24):
        dispatch(at(hour), pusher)
    for hour in range(24):
        dispatch(at(hour, 30, TUESDAY), pusher)
    assert len(pusher.sent) == 1


def test_a_reminder_already_notified_does_not_notify_again(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    ident = task("Exposé", MONDAY - timedelta(days=1))  # en retard : notifie tout de suite
    watch(at(8))
    pusher = FakePusher()
    dispatch(at(8, 1), pusher)
    assert len(pusher.sent) == 1
    finish(owner, ident)
    watch(at(8, 10))
    assert signals()[0][1:3] == ("withdrawn", "no_longer_due")
    reopen(owner, ident)
    assert watch(at(8, 20))["emitted"] == 1
    for moment in (at(8, 21), at(12), at(9, 0, TUESDAY), at(9, 0, WEDNESDAY)):
        dispatch(moment, pusher)
    assert len(pusher.sent) == 1
    assert len(cards(owner, at(9, 1, WEDNESDAY))) == 1  # la carte, elle, est revenue


def test_a_card_closed_by_the_user_stays_closed(owner: TestClient) -> None:
    ident = reminded(owner)
    [card] = cards(owner, at(8, 2))
    assert owner.post(f"/api/v1/notifications/cards/{card['id']}/close").status_code == 204
    finish(owner, ident)
    watch(at(8, 10))
    reopen(owner, ident)
    watch(at(8, 20))
    dispatch(at(8, 21), None)
    assert cards(owner, at(8, 22)) == []


def postponed(client: TestClient) -> tuple[uuid.UUID, datetime]:
    """Un rappel repousse, avec sa notification annoncee : (tache, heure du retour)."""
    ident = reminded(client)
    [card] = cards(client, at(8, 2))
    later = client.post(f"/api/v1/notifications/cards/{card['id']}/later")
    assert later.status_code == 200, later.text
    assert signals()[0][1] == "active"
    return ident, datetime.fromisoformat(later.json()["returns_at"])


def pushes_until_tuesday() -> int:
    pusher = FakePusher()
    for hour in range(9, 24):
        dispatch(at(hour, 30), pusher)
    for hour in range(24):
        dispatch(at(hour, 30, TUESDAY), pusher)
    return len(pusher.sent)


def test_a_postponed_reminder_comes_back_as_a_card_only(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """L'heure annoncee est tombee avec la cause : une notification depasserait les 3 du jour, ou
    partirait apres « aucune notification ne suivra »."""
    add_device(owner)
    ident, back = postponed(owner)
    finish(owner, ident)
    assert watch(at(8, 10))["withdrawn"] == 1
    reopen(owner, ident)
    assert watch(at(8, 20))["emitted"] == 1
    assert signals()[0][1:3] == ("done", "answered")
    assert cards(owner, back - timedelta(minutes=1)) == []
    assert len(cards(owner, back)) == 1
    assert pushes_until_tuesday() == 0


def test_undone_at_once_the_promised_notification_still_leaves(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    ident, _ = postponed(owner)
    finish(owner, ident)
    reopen(owner, ident)
    assert pushes_until_tuesday() == 1


# ------------------------------------------------------------------- son module
def test_undone_from_the_day_the_project_step_follows(owner: TestClient) -> None:
    _, line, planned = project_step(owner)
    finish(owner, planned)
    assert deliver_events() == (1, 0)
    assert projects(owner)[0]["done_tasks"] == 1
    assert reopen(owner, planned).status_code == 204
    assert events() == 1
    assert deliver_events() == (1, 0)
    [found] = projects(owner)[0]["tasks"]
    assert (found["id"], found["status"], found["completed_at"]) == (line["id"], "open", None)


def test_undone_before_the_worker_ran_nothing_closes_the_step(owner: TestClient) -> None:
    """Fin et retour livres ensemble : chacun relit l'etat, la fin ne referme rien."""
    _, _, planned = project_step(owner)
    finish(owner, planned)
    reopen(owner, planned)
    assert deliver_events() == (2, 0)
    assert projects(owner)[0]["open_tasks"] == 1


def test_an_end_and_its_undo_delivered_together_agree(owner: TestClient) -> None:
    """La fin tient deja l'etape quand le retour est valide : le retour attend, puis rouvre."""
    _, line, planned = project_step(owner)
    finish(owner, planned)
    user = owner_id()

    async def overlap(db: Database) -> None:
        async def undo() -> bool:
            async with db.transaction(user) as session:
                return await on_task_reopened(session, line["id"])

        async with db.transaction(user) as ending:
            assert await on_task_completed(ending, line["id"])
            async with db.transaction(user) as session:
                await reopen_task(session, user, uuid.UUID(planned))
            undoing = asyncio.create_task(undo())
            await asyncio.sleep(0.3)
            assert not undoing.done()
        assert await asyncio.wait_for(undoing, 5)

    run(overlap)
    assert projects(owner)[0]["open_tasks"] == 1


def test_an_end_delivered_late_reads_the_planning_of_the_moment(owner: TestClient) -> None:
    """L'etape est occupee pendant que la fin arrive et que l'utilisateur se ravise : la fin
    relit le planning une fois son tour venu, sinon l'etape resterait terminee pour toujours."""
    _, line, planned = project_step(owner)
    finish(owner, planned)
    user, ident = owner_id(), uuid.UUID(line["id"])

    async def overlap(db: Database) -> None:
        async def end() -> bool:
            async with db.transaction(user) as session:
                return await on_task_completed(session, line["id"])

        async with db.transaction(user) as busy:
            await busy.get(ProjectTask, ident, with_for_update=True)
            ending = asyncio.create_task(end())
            await asyncio.sleep(0.3)
            assert not ending.done()
            async with db.transaction(user) as session:
                await reopen_task(session, user, uuid.UUID(planned))
        assert not await asyncio.wait_for(ending, 5)

    run(overlap)
    assert projects(owner)[0]["open_tasks"] == 1


def test_an_assessment_end_delivered_late_reads_it_too(owner: TestClient) -> None:
    assert owner.put("/api/v1/modules/academic", json={"enabled": True}).status_code == 200
    project_time(owner, at(8))
    course = owner.post(f"{ACADEMIC}/courses", json={"name": "Machine Learning"}).json()["id"]
    body = {"course_id": course, "kind": "assignment", "title": "TP 2", "due_on": str(THURSDAY)}
    mine = owner.post(f"{ACADEMIC}/assessments", json=body).json()["id"]
    [(planned,)] = asyncio.run(migrator_sql("SELECT id FROM lorakus.core_tasks"))
    finish(owner, planned)
    user = owner_id()

    async def overlap(db: Database) -> None:
        async def end() -> bool:
            async with db.transaction(user) as session:
                return await on_assessment_completed(session, mine)

        async with db.transaction(user) as busy:
            await busy.get(Assessment, uuid.UUID(mine), with_for_update=True)
            ending = asyncio.create_task(end())
            await asyncio.sleep(0.3)
            assert not ending.done()
            async with db.transaction(user) as session:
                await reopen_task(session, user, uuid.UUID(str(planned)))
        assert not await asyncio.wait_for(ending, 5)

    run(overlap)
    assert len(owner.get(f"{ACADEMIC}/assessments?state=open").json()) == 1


@pytest.mark.parametrize("gesture", ["page", "event"])
def test_a_step_and_its_project_at_once_never_block_each_other(
    owner: TestClient, gesture: str
) -> None:
    """Le projet est toujours pris avant ses etapes, sinon PostgreSQL annulerait l'un des deux."""
    made, line, planned = project_step(owner)
    finish(owner, planned)
    deliver_events()
    user, ident = owner_id(), uuid.UUID(line["id"])
    if gesture == "event":
        reopen(owner, planned)

    async def overlap(db: Database) -> None:
        async def undo() -> None:
            async with db.transaction(user) as session:
                if gesture == "page":
                    await reopen_project_task(session, user, ident, at(9))
                else:
                    await on_task_reopened(session, line["id"])

        async with db.transaction(user) as busy:
            await busy.get(Project, uuid.UUID(made["id"]), with_for_update=True)
            undoing = asyncio.create_task(undo())
            await asyncio.sleep(0.3)
            assert not undoing.done()
            await busy.get(ProjectTask, ident, with_for_update=True)
        await asyncio.wait_for(undoing, 5)

    run(overlap)
    assert projects(owner)[0]["open_tasks"] == 1


def test_a_step_of_a_finished_project_brings_the_project_back(owner: TestClient) -> None:
    made, line, planned = project_step(owner)
    owner.post(f"{PROJECTS}/projects/{made['id']}/tasks", json={"title": "Déployer"})
    owner.post(f"{PROJECTS}/projects/{made['id']}/finish")
    assert reopen(owner, planned).status_code == 204
    assert deliver_events() == (1, 0)
    [back] = projects(owner)
    assert (back["status"], back["finished_at"], back["open_tasks"]) == ("active", None, 1)
    assert [t["id"] for t in back["tasks"] if t["status"] == "open"] == [line["id"]]
    assert projects(owner, "done") == []


def test_forged_events_reopen_nothing(owner: TestClient) -> None:
    from lorakus.core.events.bus import publish

    _, line, planned = project_step(owner)
    finish(owner, planned)
    deliver_events()

    async def forge(session: Any, user: uuid.UUID) -> None:
        for payload in (
            {"owner_module": "projects", "owner_ref": line["id"]},  # toujours terminee
            {"owner_module": "projects", "owner_ref": "pas-un-uuid"},
            {"owner_module": "projects", "owner_ref": str(uuid.uuid4())},
            {"owner_module": "academic", "owner_ref": line["id"]},
        ):
            await publish(session, planning.TASK_REOPENED, payload, user_id=user)

    seed(forge)
    assert deliver_events() == (4, 0)
    assert projects(owner)[0]["done_tasks"] == 1


# --------------------------------------------------------------------- le chat
def ask(client: TestClient, conversation: str, ident: object) -> tuple[list[Any], str]:
    provider = use_model(
        client, FakeReply("", tool_calls=((REOPEN, {"task_id": str(ident)}),)), "Regarde."
    )
    found = of(send(client, conversation, "En fait j'ai pas fini l'exposé"), "card")
    return found, requests(provider)[1].messages[-1].tool_results[0].content


def test_the_card_says_what_comes_back_and_nothing_moves_before_the_click(
    owner: TestClient, conversation: str
) -> None:
    ident = task("Exposé", THURSDAY)
    step(ident, "Plan")
    step(ident, "Diapos")
    finish(owner, ident, 45)
    fix_clock(owner, at(9))
    [card], _ = ask(owner, conversation, ident)
    assert card["summary"].split("\n") == [
        "Remettre à faire : « Exposé »",
        "(et ses 2 étapes terminées avec elle)",
        "Échéance : jeudi 26 novembre 2026 (dans 3 jours)",
        "Temps passé noté (45 min) : effacé",
    ]
    assert states()["Exposé"][0] == "done"
    assert confirm(owner, card) == 200
    assert {s for s, *_ in states().values()} == {"open"}


def test_the_card_says_that_the_project_comes_back(owner: TestClient, conversation: str) -> None:
    made, _, planned = project_step(owner)
    owner.post(f"{PROJECTS}/projects/{made['id']}/finish")
    fix_clock(owner, at(9))
    [card], _ = ask(owner, conversation, planned)
    assert card["summary"].split("\n") == [
        "Remettre à faire : « Lorakus : README »",
        "« Lorakus » était terminé : il redevient en cours",
    ]
    assert confirm(owner, card) == 200
    deliver_events()
    assert [p["name"] for p in projects(owner)] == ["Lorakus"]


def test_what_cannot_come_back_shows_no_card(owner: TestClient, conversation: str) -> None:
    ident = task("Exposé", THURSDAY)
    fix_clock(owner, at(9))
    found, told = ask(owner, conversation, ident)
    assert found == [] and "déjà à faire" in told
    finish(owner, ident)
    task("Exposé", THURSDAY)
    found, told = ask(owner, conversation, ident)
    assert found == [] and "La même tâche est déjà à faire" in told
    found, told = ask(owner, conversation, uuid.uuid4())
    assert found == [] and "n'existe plus" in told


def test_everything_is_checked_again_at_the_click(owner: TestClient, conversation: str) -> None:
    ident = task("Exposé", THURSDAY)
    finish(owner, ident)
    fix_clock(owner, at(9))
    [card], _ = ask(owner, conversation, ident)
    task("Exposé", THURSDAY)  # recreee entre la carte et le clic
    assert confirm(owner, card) != 200
    assert sorted(s for s, *_ in rows_of("Exposé")) == ["done", "open"]


def rows_of(title: str) -> list[tuple[Any, ...]]:
    return asyncio.run(
        migrator_sql("SELECT status FROM lorakus.core_tasks WHERE title = :t", {"t": title})
    )


def test_the_model_finds_the_finished_task_by_its_list(
    owner: TestClient, conversation: str
) -> None:
    ident = task("Exposé", THURSDAY)
    finish(owner, ident)
    provider = use_model(
        owner, FakeReply("", tool_calls=((LIST, {"which": "terminees"}),)), "Je l'ai."
    )
    send(owner, conversation, "En fait j'ai pas fini l'exposé")
    told = json.loads(requests(provider)[1].messages[-1].tool_results[0].content)
    assert [t["id"] for t in told["taches"]] == [str(ident)]


def test_the_service_refuses_a_task_still_to_do(owner: TestClient) -> None:
    ident = task("Exposé", THURSDAY)

    async def twice(session: Any, user: uuid.UUID) -> None:
        with pytest.raises(TaskStateError):
            await reopen_task(session, user, ident)
        assert (await get_task(session, ident)).status == "open"

    seed(twice)
