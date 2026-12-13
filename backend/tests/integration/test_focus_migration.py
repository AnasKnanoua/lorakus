"""Migration focus_0001 (PR 59) : le Sergent active sur les comptes existants.

La migration est rejouee pour de vrai (alembic, role lorakus_migrator) : descente de la
branche focus, comptes dans des etats differents, puis montee.
"""

import asyncio
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import migrator_sql, wipe_identity

pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[2]


def _alembic(*args: str) -> None:
    subprocess.run(  # noqa: S603 (arguments fixes, aucune entree externe)
        [sys.executable, "-m", "alembic", *args], cwd=BACKEND, check=True, capture_output=True
    )


def _user(email: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
            "VALUES (:id, :email, 'x', 'user')",
            {"id": user_id, "email": email},
        )
    )
    return user_id


def _focus(user_id: uuid.UUID, enabled: bool, config: str = "{}") -> None:
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.core_user_modules (user_id, module_id, enabled, config, "
            "updated_at) VALUES (:u, 'focus', :e, CAST(:c AS jsonb), now() - interval '1 day')",
            {"u": user_id, "e": enabled, "c": config},
        )
    )


def test_focus_is_enabled_on_every_existing_account() -> None:
    asyncio.run(wipe_identity())
    _alembic("downgrade", "focus@base")
    try:
        never = _user("jamais@example.com")  # aucune ligne : le cas de la production
        off = _user("off@example.com")
        _focus(off, enabled=False, config='{"kept": 1}')
        on = _user("on@example.com")
        _focus(on, enabled=True)
        other = _user("autre@example.com")
        asyncio.run(
            migrator_sql(
                "INSERT INTO lorakus.core_user_modules (user_id, module_id, enabled) "
                "VALUES (:u, 'projects', false)",
                {"u": other},
            )
        )
    finally:
        _alembic("upgrade", "heads")

    rows = asyncio.run(
        migrator_sql(
            "SELECT user_id, module_id, enabled, config, updated_at > now() - interval '1 hour' "
            "FROM lorakus.core_user_modules"
        )
    )
    state = {(row[0], row[1]): row[2:] for row in rows}
    assert state[(never, "focus")][:2] == (True, {})
    assert state[(off, "focus")][:2] == (True, {"kept": 1})  # configuration gardee
    assert state[(on, "focus")] == (True, {}, False)  # deja actif : pas touche
    assert state[(other, "focus")][0] is True
    assert state[(other, "projects")][0] is False  # les autres modules ne bougent pas

    audited = asyncio.run(
        migrator_sql(
            "SELECT user_id, details FROM lorakus.core_audit_events "
            "WHERE action = 'modules.enable' ORDER BY user_id"
        )
    )
    reason = {"module": "focus", "reason": "migration focus_0001"}
    assert sorted(audited, key=str) == sorted(
        [(user, reason) for user in (never, off, other)], key=str
    )

    # Rejouer la migration ne change plus rien (aucune nouvelle ligne au journal).
    _alembic("downgrade", "focus@base")
    _alembic("upgrade", "heads")
    again = asyncio.run(
        migrator_sql(
            "SELECT count(*) FROM lorakus.core_audit_events WHERE action = 'modules.enable'"
        )
    )
    assert again == [(3,)]
