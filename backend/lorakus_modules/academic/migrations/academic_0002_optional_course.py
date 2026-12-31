"""academic : devoir sans cours, un seul cours par code (D-AI)

Revision ID: academic_0002
Revises: academic_0001
Create Date: 2026-12-31

- `acad_assessments.course_id` devient facultatif. La cle composee (course_id, user_id) et la RLS
  ne changent pas : sans cours, PostgreSQL ne verifie pas la premiere (MATCH SIMPLE), et la
  cle vers core_users reste.
- La cle de comparaison des cours colle un numero aux lettres qui le precedent : « csec504 »,
  « CSEC 504 » et « CSEC-504 » sont un seul cours. Les cours deja en double sont reunis dans
  le plus ancien, qui garde son nom. Aucun devoir n'est supprime, meme si deux deviennent
  identiques : c'est a l'utilisateur de choisir. Le titre de leur tache suit le nom du cours.
  Une ligne au journal d'audit par cours reuni, sans nom.

L'ancien code tourne sur ce schema (`make rollback`) : la page Cours n'y montre pas un devoir sans
cours, mais sa tache reste partout ailleurs, et il revient avec le nouveau code. Il n'y retrouve
plus « CSEC 504 » ecrit avec une espace et peut creer un second cours : cette migration ne repasse
pas, ce double-la se repare a la main (deplacer ses devoirs, puis le supprimer).

Descente : un devoir sans cours est range dans un cours « Sans cours », jamais supprime. Les
cours reunis le restent.
"""

import re
import unicodedata
import uuid
from collections.abc import Callable, Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "academic_0002"
down_revision: str | Sequence[str] | None = "academic_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NO_COURSE = "Sans cours"
_CODE_GAP = re.compile(r"(?<=[^\W\d_])[\s\-\u2010-\u2015\u2212]+(?=\d)")


# Copies figees de service.course_key : une migration ne change pas quand le code change.
def _old_key(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(bare.casefold().split())


def _new_key(name: str) -> str:
    return _CODE_GAP.sub("", _old_key(name))


def _hold() -> None:
    """Personne n'ecrit pendant la reunion. Les cours d'abord, comme un ajout. Une correction faite
    au meme instant prend l'ordre inverse : PostgreSQL peut alors annuler l'une des deux, en
    entier et sans perte (une erreur passagere, ou une migration a relancer)."""
    op.execute("LOCK TABLE lorakus.acad_courses IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE lorakus.acad_assessments IN ACCESS EXCLUSIVE MODE")


def _merge(kept: uuid.UUID, twin: uuid.UUID, user_id: uuid.UUID) -> None:
    connection = op.get_bind()
    ids = {"kept": kept, "twin": twin}
    connection.execute(
        sa.text(
            "UPDATE lorakus.core_tasks t SET title = c.name || ' : ' || a.title "
            "FROM lorakus.acad_assessments a, lorakus.acad_courses c "
            "WHERE a.course_id = :twin AND c.id = :kept AND t.user_id = a.user_id "
            "AND t.owner_module = 'academic' AND t.owner_ref = a.id::text"
        ),
        ids,
    )
    moved = connection.execute(
        sa.text("UPDATE lorakus.acad_assessments SET course_id = :kept WHERE course_id = :twin"),
        ids,
    ).rowcount
    connection.execute(sa.text("DELETE FROM lorakus.acad_courses WHERE id = :twin"), ids)
    connection.execute(
        sa.text(
            "SELECT lorakus.audit_record(:user_id, 'academic.course_merge', 'success', NULL, "
            "jsonb_build_object('course_id', CAST(:kept AS text), 'merged', CAST(:twin AS text), "
            "'assessments', CAST(:moved AS integer)))"
        ),
        {"user_id": user_id, "kept": str(kept), "twin": str(twin), "moved": moved},
    )


def _rekey(key_of: Callable[[str], str]) -> None:
    """Donne a chaque cours sa cle ; ceux qui ont la meme sont reunis dans le plus ancien."""
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, user_id, name, name_key FROM lorakus.acad_courses "
            "ORDER BY user_id, created_at, id"
        )
    ).all()
    kept: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
    changed: list[dict[str, object]] = []
    for course_id, user_id, name, current in rows:
        key = key_of(name)
        first = kept.setdefault((user_id, key), course_id)
        if first != course_id:
            _merge(first, course_id, user_id)
        elif key != current:
            changed.append({"id": course_id, "key": key})
    if changed:
        # Jamais de collision : deux cours dont les cles se croiseraient viennent d'etre reunis.
        connection.execute(
            sa.text("UPDATE lorakus.acad_courses SET name_key = :key WHERE id = :id"), changed
        )


def upgrade() -> None:
    _hold()
    op.alter_column("acad_assessments", "course_id", nullable=True, schema="lorakus")
    _rekey(_new_key)


def downgrade() -> None:
    _hold()
    _rekey(_old_key)
    names = {"name": NO_COURSE, "key": _old_key(NO_COURSE)}
    connection = op.get_bind()
    connection.execute(
        sa.text(
            "INSERT INTO lorakus.acad_courses (id, user_id, name, name_key) "
            "SELECT gen_random_uuid(), user_id, :name, :key FROM lorakus.acad_assessments "
            "WHERE course_id IS NULL GROUP BY user_id "
            "ON CONFLICT (user_id, name_key) DO NOTHING"
        ),
        names,
    )
    connection.execute(
        sa.text(
            "UPDATE lorakus.core_tasks t SET title = c.name || ' : ' || a.title "
            "FROM lorakus.acad_assessments a, lorakus.acad_courses c "
            "WHERE a.course_id IS NULL AND c.user_id = a.user_id AND c.name_key = :key "
            "AND t.user_id = a.user_id AND t.owner_module = 'academic' "
            "AND t.owner_ref = a.id::text"
        ),
        names,
    )
    connection.execute(
        sa.text(
            "UPDATE lorakus.acad_assessments a SET course_id = c.id FROM lorakus.acad_courses c "
            "WHERE a.course_id IS NULL AND c.user_id = a.user_id AND c.name_key = :key"
        ),
        names,
    )
    op.alter_column("acad_assessments", "course_id", nullable=False, schema="lorakus")
