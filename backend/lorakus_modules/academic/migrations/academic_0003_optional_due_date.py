"""academic : devoir ou examen sans date (D-AP)

Revision ID: academic_0003
Revises: academic_0002
Create Date: 2027-01-02

`acad_assessments.due_on` devient facultatif : un devoir dit sans sa date se note quand meme, « date
a preciser ». La tache du planning accepte deja une echeance absente. Aucune donnee ne change.

L'ancien code tourne sur ce schema (`make rollback`), avec une limite : tant qu'un devoir sans date
existe, sa page Cours repond une erreur. Rien n'est perdu, et sa tache reste visible partout
ailleurs (essaye avec l'ancien code : docs/modules/academic.md, « Migration academic_0003 »).

Descente (jamais lancee par un deploiement) : un devoir sans date prend celle du jour de la
descente, sa tache aussi. Il passe donc en tete, ou l'utilisateur le verra ; jamais supprime.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "academic_0003"
down_revision: str | Sequence[str] | None = "academic_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("acad_assessments", "due_on", nullable=True, schema="lorakus")


def downgrade() -> None:
    op.execute("LOCK TABLE lorakus.acad_assessments IN ACCESS EXCLUSIVE MODE")
    op.execute(
        "UPDATE lorakus.core_tasks t SET due_on = CURRENT_DATE FROM lorakus.acad_assessments a "
        "WHERE a.due_on IS NULL AND t.due_on IS NULL AND t.user_id = a.user_id "
        "AND t.owner_module = 'academic' AND t.owner_ref = a.id::text"
    )
    op.execute("UPDATE lorakus.acad_assessments SET due_on = CURRENT_DATE WHERE due_on IS NULL")
    op.alter_column("acad_assessments", "due_on", nullable=False, schema="lorakus")
