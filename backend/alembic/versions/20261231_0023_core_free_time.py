"""core: proposer une chose a commencer pendant le temps libre (D-AK, ADR 0044)

Revision ID: 0023_core_free_time
Revises: 0022_core_planned_starts
Create Date: 2026-12-31

- core_account_settings.free_time_invites : un oui/non par compte, vrai par defaut.
- core_tasks.started_at : le dernier « Je commence » de cette tache. Sans rappel, il n'etait note
  nulle part, et Lorakus aurait propose autre chose a quelqu'un qui travaille.
- core_users_to_invite : a qui une proposition peut etre faite (un appareil abonne, une tache
  ouverte, reglage allume). Sous RLS, le worker ne voit personne sans cette fonction SECURITY
  DEFINER, qui ne rend que des identifiants.

La version precedente ignore ces ajouts et n'est pas genee par eux : une valeur par defaut est
posee par la base, une colonne peut rester vide (retour arriere de l'image seule).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023_core_free_time"
down_revision: str | Sequence[str] | None = "0022_core_planned_starts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_USERS = """
CREATE FUNCTION lorakus.core_users_to_invite()
RETURNS TABLE (user_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = lorakus, pg_temp
AS $$
  SELECT u.id FROM lorakus.core_users u
  WHERE EXISTS (SELECT 1 FROM lorakus.core_push_subscriptions p WHERE p.user_id = u.id)
    AND EXISTS (
      SELECT 1 FROM lorakus.core_tasks t WHERE t.user_id = u.id AND t.status = 'open')
    AND NOT EXISTS (
      SELECT 1 FROM lorakus.core_account_settings s
      WHERE s.user_id = u.id AND NOT s.free_time_invites)
  ORDER BY u.id
  LIMIT 1000
$$
"""


def upgrade() -> None:
    op.add_column(
        "core_account_settings",
        sa.Column("free_time_invites", sa.Boolean(), server_default=sa.true(), nullable=False),
        schema="lorakus",
    )
    op.add_column(
        "core_tasks",
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        schema="lorakus",
    )
    op.execute(_USERS)
    op.execute("REVOKE ALL ON FUNCTION lorakus.core_users_to_invite() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION lorakus.core_users_to_invite() TO lorakus_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION lorakus.core_users_to_invite()")
    op.drop_column("core_tasks", "started_at", schema="lorakus")
    op.drop_column("core_account_settings", "free_time_invites", schema="lorakus")
