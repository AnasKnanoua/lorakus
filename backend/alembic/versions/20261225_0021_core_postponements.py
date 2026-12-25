"""core: une nouvelle notification par « Plus tard » (D-Y, ADR 0044)

Revision ID: 0021_core_postponements
Revises: 0020_core_presence
Create Date: 2026-12-25

- core_signals.postponements : combien de fois ce rappel a ete repousse.
- core_interventions.round : le report qui a permis cette notification (0 : la premiere).
- « un niveau au plus par signal » devient « par signal et par report ». La contrainte garde
  son nom : pendant un deploiement, le worker de la version precedente le cite encore
  (ON CONFLICT ON CONSTRAINT), et ses lignes ont round = 0.

Le retour arriere efface les notifications des reports (sinon l'ancienne unicite echouerait).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0021_core_postponements"
down_revision: str | Sequence[str] | None = "0020_core_presence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNIQUE = "uq_core_interventions_signal_id_level"


def _unique(columns: list[str]) -> None:
    op.drop_constraint(_UNIQUE, "core_interventions", schema="lorakus", type_="unique")
    op.create_unique_constraint(_UNIQUE, "core_interventions", columns, schema="lorakus")


def upgrade() -> None:
    for table, column in (("core_signals", "postponements"), ("core_interventions", "round")):
        op.add_column(
            table,
            sa.Column(column, sa.SmallInteger(), server_default="0", nullable=False),
            schema="lorakus",
        )
    _unique(["signal_id", "level", "round"])


def downgrade() -> None:
    op.execute("DELETE FROM lorakus.core_interventions WHERE round > 0")
    _unique(["signal_id", "level"])
    op.drop_column("core_interventions", "round", schema="lorakus")
    op.drop_column("core_signals", "postponements", schema="lorakus")
