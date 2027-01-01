"""core: qui repond dans le chat, et l'etat de « Mon Claude » (ADR 0047)

Revision ID: 0024_core_my_claude
Revises: 0023_core_free_time
Create Date: 2027-01-01

- core_my_claude : une ligne par compte, le choix (« Mon Claude » ou la cle API) et ce que le
  dernier appel a donne (limite et son heure de retour, jeton refuse, panne). RLS forcee.

La version precedente ne lit pas cette table (retour arriere de l'image seule).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0024_core_my_claude"
down_revision: str | Sequence[str] | None = "0023_core_free_time"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "core_my_claude"
_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("choice", sa.Text(), server_default="my_claude", nullable=False),
        sa.Column("status", sa.Text(), server_default="untried", nullable=False),
        sa.Column("closed_until", _TS, nullable=True),
        sa.Column("status_at", _TS, server_default=sa.func.now(), nullable=False),
        sa.Column("announced", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["lorakus.core_users.id"],
            name="fk_core_my_claude_user_id_core_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_core_my_claude"),
        sa.CheckConstraint(
            "choice IN ('my_claude', 'api_key')", name="ck_core_my_claude_choice_known"
        ),
        sa.CheckConstraint(
            "status IN ('untried', 'ok', 'limit', 'refused', 'down')",
            name="ck_core_my_claude_status_known",
        ),
        sa.CheckConstraint(
            "closed_until IS NULL OR status = 'limit'", name="ck_core_my_claude_closed_by_limit"
        ),
        schema="lorakus",
    )
    op.execute(f"ALTER TABLE lorakus.{_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE lorakus.{_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_TABLE}_migrator ON lorakus.{_TABLE} TO lorakus_migrator "
        "USING (true) WITH CHECK (true)"
    )
    op.execute(
        f"CREATE POLICY {_TABLE}_owner_only ON lorakus.{_TABLE} TO lorakus_app "
        "USING (user_id = lorakus.current_user_id()) "
        "WITH CHECK (user_id = lorakus.current_user_id())"
    )


def downgrade() -> None:
    op.drop_table(_TABLE, schema="lorakus")
