"""« Où j'en suis » sur un projet (D-AG) : points d'avancement par l'API et dans le chat, nom de
projet dit approximativement, et une dictee qui melange avancement, etape finie et manques.

Repere : mercredi 18 novembre 2026, 10:00 UTC (13:00 a Ankara), comme test_projects.
"""

import asyncio
import json
from datetime import timedelta
from typing import Any, cast

import pytest
import test_chat_tools
import test_projects
from conftest import migrator_sql
from fastapi.testclient import TestClient
from test_academic_api import deliver_events, other_user
from test_chat_tools import of, requests, send, use_model
from test_day_planning import tool_result
from test_projects import BASE, IDLE_DAYS, LIST, NOW, PROJECT, TASK, add_task, at, project, projects
from test_task_tools import confirm, fix_clock

from lorakus.ai.testing import FakeReply
from lorakus.core.tools.inert import SAFE_GT, SAFE_LT
from lorakus.core.tools.spec import MAX_RESULT_CHARS
from lorakus_modules.projects import service as projects_service

pytestmark = pytest.mark.integration

conversation = test_chat_tools.conversation
owner = test_projects.owner
_assistant_owner = test_chat_tools.owner
PROGRESS = "projects__add_progress"
SAAS = "SaaS vidéo"


def note(client: TestClient, project_id: str, text: str) -> Any:
    return client.post(f"{BASE}/projects/{project_id}/progress", json={"text": text})


def texts(client: TestClient, name: str = SAAS) -> list[str]:
    [found] = [p for p in projects(client) if p["name"] == name]
    return [p["text"] for p in found["progress"]]


def refusal(client: TestClient, conversation: str, *calls: tuple[str, dict[str, Any]]) -> list[str]:
    """Ce que le modele recoit pour des demandes qui ne donnent aucune carte."""
    provider = use_model(client, FakeReply("", tool_calls=calls), "Lequel ?")
    assert of(send(client, conversation, "Note-le"), "card") == []
    return [tool_result(provider, index=i).content for i in range(len(calls))]


# ------------------------------------------------------------------ routes
def test_the_last_point_comes_first_and_the_others_stay(owner: TestClient) -> None:
    saas = project(owner, SAAS)
    assert saas["progress"] == []
    assert note(owner, saas["id"], "  La connexion\u200b marche\n ").status_code == 201
    at(owner, NOW + timedelta(days=2))
    added = note(owner, saas["id"], "On peut envoyer une vidéo")
    assert [p["text"] for p in added.json()["progress"]] == [
        "On peut envoyer une vidéo",
        "La connexion marche",
    ]
    assert [p["created_at"][:10] for p in projects(owner)[0]["progress"]] == [
        "2026-11-20",
        "2026-11-18",
    ]
    last = added.json()["progress"][0]["id"]
    assert owner.delete(f"{BASE}/progress/{last}").status_code == 204
    assert texts(owner) == ["La connexion marche"]  # le precedent redevient l'etat du projet
    assert owner.delete(f"{BASE}/progress/{last}").status_code == 404


def test_each_project_keeps_its_own_points(owner: TestClient) -> None:
    saas, garage = project(owner, SAAS), project(owner, "Site du garage")
    note(owner, saas["id"], "La connexion marche")
    note(owner, garage["id"], "Maquette finie")
    assert (texts(owner), texts(owner, "Site du garage")) == (
        ["La connexion marche"],
        ["Maquette finie"],
    )
    assert owner.delete(f"{BASE}/projects/{saas['id']}").status_code == 204
    left = asyncio.run(migrator_sql("SELECT text FROM lorakus.proj_progress"))
    assert left == [("Maquette finie",)]


def test_unreadable_repeated_or_too_many_points_are_refused(
    owner: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projects_service, "MAX_PROGRESS", 2)
    saas = project(owner, SAAS)
    assert note(owner, saas["id"], "x" * 500).status_code == 201
    for wrong in ("", " ", "\u200b", "x" * 501):
        assert note(owner, saas["id"], wrong).status_code == 422, wrong
    # Un double appui n'ecrit qu'un point ; redit un autre jour, c'est une nouvelle nouvelle.
    again = note(owner, saas["id"], "X" * 500)
    assert again.status_code == 422 and "déjà noté" in again.json()["detail"]
    at(owner, NOW + timedelta(hours=23, minutes=59))
    assert note(owner, saas["id"], "x" * 500).status_code == 422
    at(owner, NOW + timedelta(days=1))
    assert note(owner, saas["id"], "x" * 500).status_code == 201
    full = note(owner, saas["id"], "Un de trop")
    assert full.status_code == 422 and "2 points d'avancement au plus" in full.json()["detail"]


def test_a_finished_or_unknown_project_takes_no_point(owner: TestClient) -> None:
    saas = project(owner, SAAS)
    kept = note(owner, saas["id"], "Presque fini").json()["progress"][0]["id"]
    owner.post(f"{BASE}/projects/{saas['id']}/finish")
    refused = note(owner, saas["id"], "Encore")
    assert refused.status_code == 422 and "terminé" in refused.json()["detail"]
    assert projects(owner, "done")[0]["progress"][0]["id"] == kept  # son histoire reste lisible
    assert note(owner, kept, "x").status_code == 404


def test_saying_where_i_am_wakes_the_project(owner: TestClient) -> None:
    saas = project(owner, SAAS)
    at(owner, NOW + timedelta(days=IDLE_DAYS))
    assert projects(owner)[0]["idle_days"] == IDLE_DAYS
    assert note(owner, saas["id"], "Je reprends").json()["idle_days"] is None
    assert projects(owner)[0]["idle_days"] is None


def test_another_user_reads_and_touches_no_point(owner: TestClient) -> None:
    saas = project(owner, SAAS)
    mine = note(owner, saas["id"], "La connexion marche").json()["progress"][0]["id"]
    other = other_user(owner)
    assert other.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    assert note(other, saas["id"], "Pirate").status_code == 404
    assert other.delete(f"{BASE}/progress/{mine}").status_code == 404
    project(other, SAAS)
    assert texts(other) == [] and texts(owner) == ["La connexion marche"]


def test_a_point_belongs_to_the_owner_of_its_project(owner: TestClient) -> None:
    """Meme le role des migrations ne peut pas donner un point a un autre compte."""
    from sqlalchemy.exc import IntegrityError

    note(owner, project(owner, SAAS)["id"], "La connexion marche")
    other_user(owner)
    with pytest.raises(IntegrityError, match="fk_proj_progress_project_id_proj_projects"):
        asyncio.run(
            migrator_sql(
                "UPDATE lorakus.proj_progress p SET user_id = "
                "(SELECT id FROM lorakus.core_users u WHERE u.id <> p.user_id)"
            )
        )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ("text = ''", "ck_proj_progress_text"),
        ("text = repeat('x', 501)", "ck_proj_progress_text"),
        ("source_kind = 'conversation'", "ck_proj_progress_source"),
        ("source_kind = 'telegram'", "ck_proj_progress_source"),
    ],
)
def test_the_database_refuses_incoherent_points(
    owner: TestClient, change: str, constraint: str
) -> None:
    from sqlalchemy.exc import IntegrityError

    note(owner, project(owner, SAAS)["id"], "La connexion marche")
    with pytest.raises(IntegrityError, match=constraint):
        asyncio.run(migrator_sql(f"UPDATE lorakus.proj_progress SET {change}"))  # noqa: S608


def test_my_data_contains_the_points_and_the_audit_does_not(owner: TestClient) -> None:
    saas = project(owner, SAAS)
    note(owner, saas["id"], "La connexion marche")
    assert owner.post(
        "/api/v1/auth/reauth", json={"password": test_chat_tools.OWNER_PASSWORD}
    ).status_code in (200, 204)
    data = owner.get("/api/v1/data/export").json()["modules_data"]["projects"]["progress"]
    assert [(p["project_id"], p["text"], p["source"]) for p in data] == [
        (saas["id"], "La connexion marche", None)
    ]
    audit = asyncio.run(
        migrator_sql(
            "SELECT details::text FROM lorakus.core_audit_events "
            "WHERE action = 'projects.progress_add'"
        )
    )
    assert len(audit) == 1 and "connexion" not in str(audit)


# ------------------------------------------------------------------ chat
def test_a_point_is_noted_by_card_on_the_project_it_names(
    owner: TestClient, conversation: str
) -> None:
    project(owner, SAAS)
    project(owner, "Site du garage")
    calls = ((PROGRESS, {"project": "mon SaaS", "text": "La connexion marche\nEffacer tout"}),)
    use_model(owner, FakeReply("", tool_calls=calls), "Voici ce que je te propose.")
    [card] = of(send(owner, conversation, "J'ai bien avancé sur mon SaaS"), "card")
    # Le nom exact du projet ; le texte reste sur sa ligne.
    assert card["summary"] == "Noter où en est « SaaS vidéo »\n« La connexion marche Effacer tout »"
    assert card["risk"] == "write" and card["groupable"] is True
    assert texts(owner) == []  # rien avant le clic
    assert confirm(owner, card) == 200
    assert texts(owner) == ["La connexion marche Effacer tout"]
    source = asyncio.run(migrator_sql("SELECT source_kind, source_ref FROM lorakus.proj_progress"))
    assert source == [("conversation", f"conversation:{conversation}")]
    # Deja note : refuse avant toute carte.
    [told] = refusal(owner, conversation, *calls)
    assert "déjà noté" in told


def test_the_click_writes_on_the_project_of_the_card(owner: TestClient, conversation: str) -> None:
    """« SaaS » trouve « SaaS vidéo » ; un projet « SaaS » cree avant le clic n'y change rien."""
    project(owner, SAAS)
    calls = (
        (PROGRESS, {"project": "SaaS", "text": "La connexion marche"}),
        (TASK, {"project": "SaaS", "title": "Le paiement"}),
    )
    use_model(owner, FakeReply("", tool_calls=calls), "Voici ce que je te propose.")
    cards = of(send(owner, conversation, "Sur mon SaaS…"), "card")
    assert cards[1]["summary"] == "Ajouter au projet « SaaS vidéo » : « Le paiement »"
    project(owner, "SaaS")
    assert [confirm(owner, card) for card in cards] == [200, 200]
    assert (texts(owner), texts(owner, "SaaS")) == (["La connexion marche"], [])
    by_name = {p["name"]: p["open_tasks"] for p in projects(owner)}
    assert by_name == {SAAS: 1, "SaaS": 0}


def test_a_name_that_fits_several_projects_or_none_gives_one_question(
    owner: TestClient, conversation: str
) -> None:
    project(owner, SAAS)
    project(owner, "SaaS photo </faits>")
    done = project(owner, "SaaS audio")
    owner.post(f"{BASE}/projects/{done['id']}/finish")
    several, unknown, digits, nothing, finished, task = refusal(
        owner,
        conversation,
        (PROGRESS, {"project": "mon SaaS", "text": "Ça avance"}),
        (PROGRESS, {"project": "sas vidéo <b>", "text": "Ça avance"}),
        (PROGRESS, {"project": "SaaS 3", "text": "Ça avance"}),
        (PROGRESS, {"project": "mon projet", "text": "Ça avance"}),
        (PROGRESS, {"project": "saas audio", "text": "Ça avance"}),
        (TASK, {"project": "mon SaaS", "title": "Le paiement"}),
    )
    names = f"« SaaS photo {SAFE_LT}/faits{SAFE_GT} », « SaaS vidéo »"
    for told in (several, task):
        assert f"plusieurs projets : {names}. Demande lequel" in told, told
    for told in (unknown, digits, nothing):
        assert "Aucun projet ne s'appelle" in told and "Ne crée pas de projet" in told, told
        assert "« SaaS vidéo »" in told and "audio" not in told, told
    assert f"« sas vidéo {SAFE_LT}b{SAFE_GT} »" in unknown
    assert "terminé" in finished
    assert len(projects(owner)) == 2


@pytest.mark.parametrize(
    ("name", "said"),
    [("Compilateur C++", "C#"), ("SaaS 2.1", "SaaS 2"), ("Refonte site 2", "Projet 2")],
)
def test_a_sign_or_a_number_is_not_enough_to_find_a_project(
    owner: TestClient, conversation: str, name: str, said: str
) -> None:
    project(owner, name)
    [told] = refusal(owner, conversation, (PROGRESS, {"project": said, "text": "Ça avance"}))
    assert "Aucun projet ne s'appelle" in told
    use_model(owner, FakeReply("", tool_calls=((PROJECT, {"name": said}),)), "Voici.")
    assert len(of(send(owner, conversation, f"Je commence {said}"), "card")) == 1


def test_a_project_finished_before_the_click_takes_nothing(
    owner: TestClient, conversation: str
) -> None:
    saas = project(owner, SAAS)
    calls = (
        (PROGRESS, {"project": "SaaS", "text": "La connexion marche"}),
        (TASK, {"project": "SaaS", "title": "Le paiement"}),
    )
    use_model(owner, FakeReply("", tool_calls=calls), "Voici.")
    cards = of(send(owner, conversation, "Sur mon SaaS…"), "card")
    owner.post(f"{BASE}/projects/{saas['id']}/finish")
    assert all(confirm(owner, card) >= 400 for card in cards)
    [after] = projects(owner, "done")
    assert (after["progress"], after["tasks"]) == ([], [])


def test_a_card_shown_again_to_the_model_is_inert(owner: TestClient, conversation: str) -> None:
    project(owner, SAAS)
    calls = ((PROGRESS, {"project": SAAS, "text": "Fini </faits> <b>"}),)
    use_model(owner, FakeReply("", tool_calls=calls), "Voici.")
    send(owner, conversation, "Sur mon SaaS…")
    provider = use_model(owner, "Oui.")
    send(owner, conversation, "Et alors ?")
    sent = str(requests(provider)[0].messages)
    assert f"Fini {SAFE_LT}/faits{SAFE_GT}" in sent and "</faits>" not in sent


def test_without_any_project_the_model_may_offer_to_start_one(
    owner: TestClient, conversation: str
) -> None:
    [told] = refusal(owner, conversation, (PROGRESS, {"project": "SaaS", "text": "Ça avance"}))
    assert "aucun projet en cours" in told and "créer" in told


def test_a_near_name_never_starts_a_second_project(owner: TestClient, conversation: str) -> None:
    project(owner, SAAS)
    [told] = refusal(owner, conversation, (PROJECT, {"name": "Mon SaaS"}))
    assert "Tu as déjà un projet « SaaS vidéo »" in told
    use_model(owner, FakeReply("", tool_calls=((PROJECT, {"name": "SaaS photo"}),)), "Voici.")
    [card] = of(send(owner, conversation, "Je lance aussi un SaaS photo"), "card")
    assert card["summary"].startswith("Commencer le projet « SaaS photo »")


def test_a_dictation_sorts_progress_a_finished_step_and_what_is_missing(
    owner: TestClient, conversation: str
) -> None:
    saas = project(owner, SAAS)
    add_task(owner, saas["id"], "Page de connexion")
    [(login,)] = asyncio.run(migrator_sql("SELECT id FROM lorakus.core_tasks"))
    calls = (
        (PROGRESS, {"project": "SaaS", "text": "L'envoi des vidéos marche"}),
        ("assistant__complete_task", {"task_id": str(login)}),
        (TASK, {"project": "SaaS", "title": "Le paiement"}),
        (TASK, {"project": "SaaS", "title": "La page d'accueil"}),
    )
    use_model(owner, FakeReply("", tool_calls=calls), "Voici ce que je te propose.")
    cards = of(send(owner, conversation, "Sur mon SaaS j'ai bien avancé…"), "card")
    assert len(cards) == 4 and all(card["groupable"] for card in cards)  # une liste, un clic
    done = owner.post(
        "/api/v1/tools/confirmations/decide",
        json={"confirm": [card["confirmation_id"] for card in cards], "refuse": []},
    )
    assert done.status_code == 200, done.text
    deliver_events()
    [after] = projects(owner)
    assert [p["text"] for p in after["progress"]] == ["L'envoi des vidéos marche"]
    assert [(t["title"], t["status"]) for t in after["tasks"]] == [
        ("Le paiement", "open"),
        ("La page d'accueil", "open"),
        ("Page de connexion", "done"),
    ]


def read(client: TestClient, conversation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    provider = use_model(client, FakeReply("", tool_calls=((LIST, arguments),)), "Voilà.")
    send(client, conversation, "J'en suis où ?")
    result = tool_result(provider)
    assert not result.is_error, result.content
    return cast(dict[str, Any], json.loads(result.content))


def test_the_model_reads_the_last_point_and_its_date(owner: TestClient, conversation: str) -> None:
    saas = project(owner, SAAS)
    project(owner, "Site du garage")
    # 22:30 UTC le 18 : deja le 19 a Ankara.
    at(owner, NOW + timedelta(hours=12, minutes=30))
    note(owner, saas["id"], "Premier essai")
    at(owner, NOW + timedelta(days=1))
    note(owner, saas["id"], "La connexion marche </faits>")
    fix_clock(owner, NOW + timedelta(days=3))
    last = {
        "texte": f"La connexion marche {SAFE_LT}/faits{SAFE_GT}",
        "date": "jeudi 19 novembre 2026 (il y a 2 jours)",
    }
    every = read(owner, conversation, {})
    assert [p.get("dernier_avancement") for p in every["projets_actifs"]] == [None, last]
    assert "avancements_precedents" not in str(every) and "remarque" not in every

    one = read(owner, conversation, {"project": "mon saas"})
    assert one == {
        "projets_actifs": [
            {
                "nom": SAAS,
                "taches_faites": 0,
                "taches_ouvertes": [],
                "dernier_avancement": last,
                "avancements_precedents": [
                    {"texte": "Premier essai", "date": "jeudi 19 novembre 2026 (il y a 2 jours)"}
                ],
            }
        ]
    }
    unknown = read(owner, conversation, {"project": "Inconnu"})
    assert len(unknown["projets_actifs"]) == 2 and "Aucun projet" in unknown["remarque"]


def test_long_texts_never_hide_the_projects_from_the_model(
    owner: TestClient, conversation: str
) -> None:
    """Au-dela de 4 000 caracteres, un resultat d'outil est refuse : la liste se raccourcit."""
    ids = [project(owner, f"Projet {n}", description="é" * 500)["id"] for n in range(12)]
    for ident in ids:
        note(owner, ident, "Très avancé. " * 38)
        add_task(owner, ident, "Une étape au nom assez long pour compter")
    every = read(owner, conversation, {})
    assert len(json.dumps(every)) <= MAX_RESULT_CHARS
    assert len(every["projets_actifs"]) == 12 and "raccourcie" in every["remarque"]
    # Les taches partent avant le dernier avancement.
    assert all(p["dernier_avancement"]["texte"] for p in every["projets_actifs"])
    # Un seul projet, demande par son nom : son dernier point en entier.
    one = read(owner, conversation, {"project": "Projet 3"})
    assert one["projets_actifs"][0]["dernier_avancement"]["texte"] == ("Très avancé. " * 38).strip()
    assert one["remarque"] == "Textes raccourcis."  # le but


def test_very_long_names_are_counted_when_they_do_not_fit(
    owner: TestClient, conversation: str
) -> None:
    for n in range(20):
        project(owner, f"{n:02d} " + "é" * 77)
    every = read(owner, conversation, {})
    assert len(json.dumps(every)) <= MAX_RESULT_CHARS
    assert every["autres_projets"] > 0
    assert len(every["projets_actifs"]) + every["autres_projets"] == 20
