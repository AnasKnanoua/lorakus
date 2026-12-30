"""projects : points d'avancement (D-AG)

Revision ID: projects_0003
Revises: projects_0002
Create Date: 2026-12-30

« Ou j'en suis » : un court texte date, attache a un projet. Les anciens sont gardes : le
dernier est l'etat du projet, les autres son histoire. Classe personal. RLS forcee. Cle
composee (project_id, user_id), comme proj_tasks : un point appartient forcement au
proprietaire du projet. L'index sert la seule lecture : les points d'un projet, par date.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "projects_0003"
down_revision: str | Sequence[str] | None = "projects_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "proj_progress"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["lorakus.core_users.id"],
            name=f"fk_{_TABLE}_user_id_core_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=f"pk_{_TABLE}"),
        sa.ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["lorakus.proj_projects.id", "lorakus.proj_projects.user_id"],
            name=f"fk_{_TABLE}_project_id_proj_projects",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("char_length(text) BETWEEN 1 AND 500", name="text"),
        sa.CheckConstraint(
            "source_kind IN ('user', 'conversation') "
            "AND (source_kind = 'conversation') = (source_ref IS NOT NULL) "
            "AND (source_ref IS NULL OR char_length(source_ref) BETWEEN 1 AND 200)",
            name="source",
        ),
        schema="lorakus",
    )
    op.create_index(
        f"ix_{_TABLE}_project_id_created_at",
        _TABLE,
        ["project_id", "created_at"],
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
