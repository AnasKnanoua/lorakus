"""core: couper les notifications au debut des taches prevues (D-AJ, ADR 0044)

Revision ID: 0022_core_planned_starts
Revises: 0021_core_postponements
Create Date: 2026-12-31

Un oui/non par compte, vrai par defaut. La version precedente ignore cette colonne et n'est pas
genee par elle : la valeur par defaut est posee par la base (retour arriere de l'image seule).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022_core_planned_starts"
down_revision: str | Sequence[str] | None = "0021_core_postponements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "core_account_settings",
        sa.Column("planned_starts", sa.Boolean(), server_default=sa.true(), nullable=False),
        schema="lorakus",
    )


def downgrade() -> None:
    op.drop_column("core_account_settings", "planned_starts", schema="lorakus")
