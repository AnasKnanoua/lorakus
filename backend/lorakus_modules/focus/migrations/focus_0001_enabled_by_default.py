"""focus : le Sergent active sur les comptes existants (PR 59)

Revision ID: focus_0001
Revises:
Create Date: 2026-12-13

Migration de donnees seulement : le Sergent n'a aucune table. La recette du 2026-12-13 a
montre trois semaines sans aucun rappel : le module n'avait aucun bouton d'activation dans
l'interface et n'avait jamais ete active. Les nouveaux comptes l'ont des leur creation
(ModuleService.enable_essentials) ; cette migration rattrape les comptes existants.

Une ligne « desactive » deja presente est elle aussi activee : avant cette PR, rien dans
l'interface ne permettait de desactiver le Sergent, donc aucune ne traduit un choix fait en
connaissance de cause. La configuration enregistree est gardee. Chaque activation est
inscrite au journal d'audit (raison : migration focus_0001).

Descente : ne change rien. Desactiver le Sergent a la descente couperait les rappels sans
que l'utilisateur l'ait demande ; il peut toujours le desactiver lui-meme.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "focus_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("focus",)
depends_on: str | Sequence[str] | None = "0004_core_user_modules"

_ENABLE = """
WITH enabled AS (
  INSERT INTO lorakus.core_user_modules (user_id, module_id, enabled)
  SELECT u.id, 'focus', true FROM lorakus.core_users u
  ON CONFLICT (user_id, module_id) DO UPDATE
    SET enabled = true, updated_at = now()
    WHERE NOT lorakus.core_user_modules.enabled
  RETURNING user_id
)
SELECT lorakus.audit_record(
  user_id, 'modules.enable', 'success', NULL,
  '{"module": "focus", "reason": "migration focus_0001"}'::jsonb
)
FROM enabled
"""


def upgrade() -> None:
    op.execute(_ENABLE)


def downgrade() -> None:
    pass
