"""core: derniere declaration « je vais dormir » / « je suis debout » (PR 60, ADR 0044)

Revision ID: 0020_core_presence
Revises: 0019_core_telegram
Create Date: 2026-12-13

- core_presence : une ligne par utilisateur, remplacee a chaque declaration (application ou
  Telegram) ; aucun historique. Sert a estimer l'eveil, avec la derniere activite (sessions,
  Telegram), pour decider quand une notification peut partir. Classe personal, RLS forcee.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020_core_presence"
down_revision: str | Sequence[str] | None = "0019_core_telegram"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "core_presence"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("declared_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["lorakus.core_users.id"],
            name=f"fk_{_TABLE}_user_id_core_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=f"pk_{_TABLE}"),
        sa.CheckConstraint("state IN ('asleep', 'awake')", name="state"),
        sa.CheckConstraint("source IN ('app', 'telegram')", name="source"),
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
