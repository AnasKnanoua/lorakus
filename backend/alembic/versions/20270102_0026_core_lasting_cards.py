"""core: cartes qui attendent sept jours (D-AR)

Revision ID: 0026_core_lasting_cards
Revises: 0025_core_task_spread
Create Date: 2027-01-02

- `replaced_by` : la carte plus recente qui a pris sa place. Posee avec `cancelled_at`, dans la
  meme ecriture : une version precedente de l'API lit « refusee », jamais « en attente ».
- `core_users_with_expired_cards` : les utilisateurs dont une carte expiree garde des arguments.
  Le job n'a pas d'utilisateur, donc aucune ligne visible sous la RLS ; cette fonction ne rend
  que des identifiants, et l'effacement se fait ensuite sous la RLS de chacun. Une heure de
  marge : un clic parti juste avant l'expiration lirait des arguments vides.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0026_core_lasting_cards"
down_revision: str | Sequence[str] | None = "0025_core_task_spread"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "core_tool_confirmations"
_USERS = """
CREATE FUNCTION lorakus.core_users_with_expired_cards()
RETURNS TABLE (user_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = lorakus, pg_temp
AS $$
  SELECT DISTINCT c.user_id FROM lorakus.core_tool_confirmations c
  WHERE c.arguments <> '{}'::jsonb AND c.expires_at < now() - interval '1 hour'
  ORDER BY c.user_id
  LIMIT 1000
$$
"""


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("replaced_by", sa.Uuid(), nullable=True), schema="lorakus")
    op.create_unique_constraint(
        "uq_core_tool_confirmations_id_user_id", _TABLE, ["id", "user_id"], schema="lorakus"
    )
    # Avec l'utilisateur : une cle etrangere simple ignorerait la RLS. Sans action a la
    # suppression : celle du compte retire toutes ses lignes dans la meme instruction.
    op.create_foreign_key(
        "fk_core_tool_confirmations_replaced_by",
        _TABLE,
        _TABLE,
        ["replaced_by", "user_id"],
        ["id", "user_id"],
        source_schema="lorakus",
        referent_schema="lorakus",
    )
    op.create_check_constraint(
        "ck_core_tool_confirmations_replaced",
        _TABLE,
        "replaced_by IS NULL OR (cancelled_at IS NOT NULL AND replaced_by <> id)",
        schema="lorakus",
    )
    op.execute(f"GRANT UPDATE (replaced_by) ON lorakus.{_TABLE} TO lorakus_app")
    op.execute(_USERS)
    op.execute("REVOKE ALL ON FUNCTION lorakus.core_users_with_expired_cards() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION lorakus.core_users_with_expired_cards() TO lorakus_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION lorakus.core_users_with_expired_cards()")
    for name, kind in (
        ("ck_core_tool_confirmations_replaced", "check"),
        ("fk_core_tool_confirmations_replaced_by", "foreignkey"),
        ("uq_core_tool_confirmations_id_user_id", "unique"),
    ):
        op.drop_constraint(name, _TABLE, schema="lorakus", type_=kind)
    op.drop_column(_TABLE, "replaced_by", schema="lorakus")
