"""Bouton de capture de l'application (PR 62) : POST /api/v1/capture.

Le Core range le texte par le module qui declare la capture (la boite a idees de `projects`),
comme un message au bot Telegram ; l'idee a la provenance d'une idee ecrite dans la page
(`user`), et seul le journal d'audit garde le canal `app`.
"""

import asyncio
from typing import Any, cast

import pytest
from conftest import migrator_sql
from fastapi.testclient import TestClient
from test_academic_api import other_user
from test_projects import BASE
from test_projects import _assistant_owner as _assistant_owner  # fixtures reutilisees
from test_projects import owner as owner

from lorakus_modules.projects.service import MAX_IDEA_CHARS

pytestmark = pytest.mark.integration

CAPTURE = "/api/v1/capture"


def ideas(client: TestClient) -> list[str]:
    return [i["text"] for i in cast(list[dict[str, Any]], client.get(f"{BASE}/ideas").json())]


def sql(query: str) -> list[tuple[Any, ...]]:
    return asyncio.run(migrator_sql(query))


def test_a_capture_lands_in_the_idea_box_as_the_user_wrote_it(owner: TestClient) -> None:
    response = owner.post(CAPTURE, json={"text": "  Une appli\npour réviser  "})
    assert response.status_code == 201
    assert response.json() == {"message": "Idée notée dans ta boîte : « Une appli pour réviser »"}
    assert ideas(owner) == ["Une appli pour réviser"]
    assert sql("SELECT source_kind, source_ref FROM lorakus.proj_ideas") == [("user", None)]
    [(details,)] = sql(
        "SELECT details FROM lorakus.core_audit_events WHERE action = 'projects.idea_add'"
    )
    assert details["channel"] == "app"
    assert "réviser" not in str(details)  # jamais le texte au journal


def test_the_module_refusals_are_shown_as_they_are(owner: TestClient) -> None:
    owner.post(CAPTURE, json={"text": "Même idée"})
    twice = owner.post(CAPTURE, json={"text": "même IDÉE"})
    assert twice.status_code == 422
    assert twice.json() == {"detail": "Cette idée est déjà dans ta boîte."}
    too_long = owner.post(CAPTURE, json={"text": "x" * (MAX_IDEA_CHARS + 1)})
    assert too_long.status_code == 422
    assert too_long.json()["detail"] == f"Idée trop longue ({MAX_IDEA_CHARS} caractères au plus)."
    blank = owner.post(CAPTURE, json={"text": "   "})
    assert blank.status_code == 422
    assert blank.json() == {"detail": "Écris ton idée."}
    assert ideas(owner) == ["Même idée"]


def test_the_request_itself_is_bounded(owner: TestClient) -> None:
    """Refusee par le schema de la route, avant le module (detail = liste d'erreurs)."""
    for body in ({}, {"text": ""}, {"text": "x" * 4097}, {"text": "idée", "channel": "telegram"}):
        response = owner.post(CAPTURE, json=body)
        assert response.status_code == 422
        assert isinstance(response.json()["detail"], list), body
    assert ideas(owner) == []


def test_without_the_idea_box_nothing_is_noted(owner: TestClient) -> None:
    assert owner.put("/api/v1/modules/projects", json={"enabled": False}).status_code == 200
    response = owner.post(CAPTURE, json={"text": "Une idée"})
    assert response.status_code == 409
    assert "désactivée" in response.json()["detail"]
    assert sql("SELECT count(*) FROM lorakus.proj_ideas") == [(0,)]


def test_a_capture_needs_a_session_and_stays_in_its_box(owner: TestClient) -> None:
    other = other_user(owner)
    assert other.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    assert other.post(CAPTURE, json={"text": "Idée de l'autre"}).status_code == 201
    assert ideas(owner) == []
    assert ideas(other) == ["Idée de l'autre"]

    anonymous = TestClient(owner.app, base_url=str(owner.base_url))
    assert anonymous.post(CAPTURE, json={"text": "Idée anonyme"}).status_code == 401
    assert sql("SELECT count(*) FROM lorakus.proj_ideas") == [(1,)]
