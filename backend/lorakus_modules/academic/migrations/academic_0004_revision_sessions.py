"""academic : seances de revision d'un examen (D-AQ)

Revision ID: academic_0004
Revises: academic_0003
Create Date: 2027-01-02

`acad_assessments.sessions` dit d'ou viennent les seances d'un examen :
- nul : aucune (un devoir, un examen sans date, passe, ou note avant cette version) ;
- auto : posees par Lorakus, il les tient a jour ;
- own : l'utilisateur avait deja decoupe sa tache ; ses etapes sont gardees, seulement reparties ;
- off : il les a retirees ; elles ne reviennent pas.

Les seances sont des etapes de la tache, dans le planning. Aucune donnee ne change ici.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "academic_0004"
down_revision: str | Sequence[str] | None = "academic_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "acad_assessments", sa.Column("sessions", sa.Text(), nullable=True), schema="lorakus"
    )
    op.create_check_constraint(
        "sessions",
        "acad_assessments",
        "sessions IS NULL OR sessions IN ('auto', 'own', 'off')",
        schema="lorakus",
    )


def downgrade() -> None:
    op.drop_constraint("ck_acad_assessments_sessions", "acad_assessments", schema="lorakus")
    op.drop_column("acad_assessments", "sessions", schema="lorakus")
