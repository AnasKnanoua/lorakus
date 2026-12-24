"""Table du module Révisions (migration revision_0001). RLS forcee.

`rev_settings` : une ligne par utilisateur, son rappel quotidien. Les jours sont ceux de la
semaine ISO (1 : lundi, 7 : dimanche) ; l'heure est celle du fuseau du compte.
"""

import uuid
from datetime import date, datetime, time

from sqlalchemy import ARRAY, Boolean, Date, DateTime, ForeignKey, SmallInteger, Text, Time, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from lorakus.db.base import Base


class RevisionSettings(Base):
    __tablename__ = "rev_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean)
    remind_at: Mapped[time] = mapped_column(Time)
    days: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))
    # Page de révision : une page privee, dont l'adresse peut suffire a l'ouvrir. Comme une
    # adresse ICS : chiffree (AES-256-GCM, cle des connecteurs, liee a l'utilisateur).
    # Jamais dans un signal, une notification, un journal, l'export ni un appel a un modele.
    url_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Dernier changement de l'heure, des jours ou de l'activation : une heure deja passee a ce
    # moment-la ne declenche rien le jour meme.
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Jour local de la derniere « Session faite » : aucun rappel ce jour-la.
    last_done_on: Mapped[date | None] = mapped_column(Date, nullable=True)
