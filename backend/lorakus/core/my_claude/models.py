"""« Mon Claude » : le choix du compte et l'etat de l'abonnement (migration 0024). RLS forcee."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Text, Uuid, false, func
from sqlalchemy.orm import Mapped, mapped_column

from lorakus.db.base import Base


class MyClaudeRow(Base):
    """Une ligne absente : « Mon Claude » choisi, jamais essaye."""

    __tablename__ = "core_my_claude"
    __table_args__ = (
        CheckConstraint("choice IN ('my_claude', 'api_key')", name="choice_known"),
        CheckConstraint(
            "status IN ('untried', 'ok', 'limit', 'refused', 'down')", name="status_known"
        ),
        CheckConstraint("closed_until IS NULL OR status = 'limit'", name="closed_by_limit"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True
    )
    choice: Mapped[str] = mapped_column(Text, server_default="my_claude")
    # Ce que le dernier appel a donne.
    status: Mapped[str] = mapped_column(Text, server_default="untried")
    # Limite : l'heure du retour, celle d'Anthropic si elle est utilisable. Vide : inconnue.
    closed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Cet etat a deja ete dit dans le chat.
    announced: Mapped[bool] = mapped_column(Boolean, server_default=false())
