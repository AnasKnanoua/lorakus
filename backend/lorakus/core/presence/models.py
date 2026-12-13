"""Derniere declaration « je vais dormir » / « je suis debout » (migration 0020). RLS forcee.

Une seule ligne par utilisateur, remplacee a chaque declaration : aucun historique (ADR 0044).
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from lorakus.db.base import Base


class PresenceRow(Base):
    __tablename__ = "core_presence"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(Text)  # asleep | awake
    declared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(Text)  # app | telegram
