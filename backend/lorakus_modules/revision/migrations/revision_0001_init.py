"""revision: réglages du rappel quotidien

Revision ID: revision_0001
Revises:
Create Date: 2026-12-24

Branche Alembic du module : elle ne depend que du Core (core_users, core_signals et la
fonction core_users_with_module, lue par le job du rappel). Classe personal. RLS forcee.
Contraintes nommees court (la convention de nommage ajoute deja le prefixe ck_<table>_) et
ecrites pour ne jamais valoir NULL.

- rev_settings : une ligne par utilisateur (sa cle). Un rappel active a toujours un lien, et
  un lien est toujours chiffre : la base le garantit meme si le code se trompe.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "revision_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("revision",)
depends_on: str | Sequence[str] | None = "0018_core_preparations"


def upgrade() -> None:
    op.create_table(
        "rev_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("remind_at", sa.Time(), nullable=False),
        sa.Column("days", sa.ARRAY(sa.SmallInteger()), nullable=False),
        sa.Column("url_ciphertext", sa.Text(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_done_on", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["lorakus.core_users.id"],
            name="fk_rev_settings_user_id_core_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_rev_settings"),
        sa.CheckConstraint(
            "cardinality(days) BETWEEN 1 AND 7 "
            "AND days <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[] "
            "AND array_position(days, NULL) IS NULL",
            name="days",
        ),
        sa.CheckConstraint(
            "url_ciphertext IS NULL OR url_ciphertext LIKE 'v1:%'", name="url_encrypted"
        ),
        sa.CheckConstraint("NOT enabled OR url_ciphertext IS NOT NULL", name="enabled"),
        schema="lorakus",
    )
    op.execute("ALTER TABLE lorakus.rev_settings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE lorakus.rev_settings FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY rev_settings_migrator ON lorakus.rev_settings TO lorakus_migrator "
        "USING (true) WITH CHECK (true)"
    )
    op.execute(
        "CREATE POLICY rev_settings_owner_only ON lorakus.rev_settings TO lorakus_app "
        "USING (user_id = lorakus.current_user_id()) "
        "WITH CHECK (user_id = lorakus.current_user_id())"
    )


def downgrade() -> None:
    op.drop_table("rev_settings", schema="lorakus")
