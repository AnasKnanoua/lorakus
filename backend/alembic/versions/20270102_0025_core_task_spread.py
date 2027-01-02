"""core: etapes reparties jusqu'a une echeance (D-AQ)

Revision ID: 0025_core_task_spread
Revises: 0024_core_my_claude
Create Date: 2027-01-02

`spread_from` : le jour ou commencent les seances de revision d'un examen. Le planificateur n'en
propose alors que la part de chaque jour. Seule une tache entiere en a un ; nul pour toutes celles
qui existent.

La version precedente ignore cette colonne (retour arriere de l'image seule) : les seances restent
des etapes ordinaires, proposees les unes apres les autres sans attendre leur jour.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025_core_task_spread"
down_revision: str | Sequence[str] | None = "0024_core_my_claude"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "core_tasks", sa.Column("spread_from", sa.Date(), nullable=True), schema="lorakus"
    )
    op.create_check_constraint(
        "spread_from",
        "core_tasks",
        "spread_from IS NULL OR parent_id IS NULL",
        schema="lorakus",
    )


def downgrade() -> None:
    op.drop_constraint("ck_core_tasks_spread_from", "core_tasks", schema="lorakus")
    op.drop_column("core_tasks", "spread_from", schema="lorakus")
