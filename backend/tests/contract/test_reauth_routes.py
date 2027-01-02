"""Ou une preuve d'identite recente est exigee (PR 62) : l'export des donnees et le compte.

Toute suppression (souvenirs, conversations, cartes du chat) se confirme par un simple
« Es-tu sur ? » ; le mot de passe n'est redemande que pour sortir toutes les donnees ou
changer ce qui protege le compte (double authentification, cles d'API), et pour une carte
sensitive qui n'est pas une suppression exemptee. Ces tests figent les listes : une route ou
un outil ajoute ou retire doit etre une decision ecrite (ADR 0039 et 0040).
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from pydantic import BaseModel

from lorakus.api.app import create_app
from lorakus.api.auth import recent_user
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.tools.spec import Lasting, ToolCall, ToolSpec

EXPECTED = {
    ("GET", "/v1/data/export"),
    ("POST", "/v1/auth/totp/setup"),
    ("POST", "/v1/auth/totp/confirm"),
    ("POST", "/v1/auth/totp/disable"),
    ("POST", "/v1/auth/totp/backup-codes"),
    ("POST", "/v1/auth/api-keys"),
    ("DELETE", "/v1/auth/api-keys/{key_id}"),
}


def _routes(routes: list[Any]) -> Iterator[APIRoute]:
    """Les routes de l'application, routeurs inclus (FastAPI 0.162 ne les aplatit plus)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from _routes(route.original_router.routes)


def _needs_proof(dependant: Dependant) -> bool:
    return dependant.call is recent_user or any(_needs_proof(d) for d in dependant.dependencies)


def test_only_the_export_and_the_account_ask_for_a_recent_proof_of_identity() -> None:
    found = {
        (method, route.path)
        for route in _routes(create_app().routes)
        if _needs_proof(route.dependant)
        for method in route.methods or ()
    }
    assert found == EXPECTED


def test_the_walk_sees_module_and_nested_routes() -> None:
    """Le parcours voit les routes des modules : sans cela, le test ci-dessus ne prouve rien."""
    paths = {route.path for route in _routes(create_app().routes)}
    assert "/v1/memory/forget-all" in paths
    assert "/v1/capture" in paths
    assert "/conversations" in paths  # routeur du module assistant, prefixe porte par l'inclusion


# ------------------------------------------------- cartes du chat (ToolSpec.proof_exempt)
def test_only_deletions_are_confirmed_by_the_card_alone() -> None:
    """Exemptes de preuve d'identite : ces deux suppressions, et rien d'autre (PR 62).

    Tout autre outil sensitive, d'aujourd'hui ou d'un futur module, garde la preuve.
    """
    registry = ModuleRegistry.from_entry_points()
    exempt = sorted(t.name for m in registry for t in m.tools if t.proof_exempt)
    assert exempt == ["assistant.delete_task", "assistant.forget_memory"]
    assert all(t.risk == "sensitive" for m in registry for t in m.tools if t.proof_exempt)


def test_what_a_list_validated_in_one_click_never_runs() -> None:
    """PR 64c : toute action sensitive, et les suppressions `write` nommees ici. Un outil qui
    retire quelque chose doit s'y ajouter (`alone`)."""
    tools = [t for m in ModuleRegistry.from_entry_points() for t in m.tools]
    assert not any(t.groupable for t in tools if t.risk != "write")
    assert [t.name for t in tools if t.risk == "write" and not t.groupable] == [
        "assistant.cancel_reminder"
    ]


# ------------------------------------------------- cartes de sept jours (ToolSpec.lasting, D-AR)
def test_only_four_additions_wait_seven_days() -> None:
    """Tout le reste expire en dix minutes : modifier, terminer, annuler, oublier."""
    tools = [t for m in ModuleRegistry.from_entry_points() for t in m.tools]
    lasting = {t.name: t for t in tools if t.lasting is not None}
    assert sorted(lasting) == [
        "academic.add_assessment",
        "assistant.add_task",
        "assistant.set_reminder",
        "projects.add_project",
    ]
    assert {t.risk for t in lasting.values()} == {"write"}
    # Une carte n'en remplace une autre, et ne change d'heure, que la ou c'est ecrit.
    kept = {name: t.lasting for name, t in lasting.items() if t.lasting}
    assert [n for n, k in kept.items() if k.revise] == ["academic.add_assessment"]
    assert [n for n, k in kept.items() if k.retime] == ["assistant.set_reminder"]


@pytest.mark.parametrize(
    ("risk", "alone"), [("read", False), ("button", False), ("sensitive", False), ("write", True)]
)
def test_nothing_but_an_addition_can_wait_seven_days(risk: Any, alone: bool) -> None:
    async def handler(_call: ToolCall, _args: Any) -> dict[str, Any]:
        return {}

    async def text(_call: ToolCall, _args: Any) -> str:
        return "carte"

    async def check(_call: ToolCall, _args: Any) -> None: ...

    kept = Lasting(lambda _args: "nom", text, check)
    with pytest.raises(ValueError, match="peut attendre 7 jours"):
        ToolSpec(
            "alpha.add", "x", risk, BaseModel, handler, summary=text, alone=alone, lasting=kept
        )


def test_only_a_sensitive_tool_can_skip_the_proof() -> None:
    async def handler(_call: ToolCall, _args: Any) -> dict[str, Any]:
        return {}

    async def summary(_call: ToolCall, _args: Any) -> str:
        return "carte"

    for risk in ("read", "button", "write"):
        with pytest.raises(ValueError, match="seule une action sensitive"):
            ToolSpec(
                "alpha.forget", "x", risk, BaseModel, handler, summary=summary, proof_exempt=True
            )
    assert (
        ToolSpec("alpha.forget", "x", "sensitive", BaseModel, handler, summary=summary).proof_exempt
        is False
    )
