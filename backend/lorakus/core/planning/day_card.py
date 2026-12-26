"""Un cadre du jour propose, sous la forme que l'outil du cadre du jour attend (ADR 0040).

L'outil du plan (chat) et le rapport du Sergent lisent le meme calcul : la carte a confirmer est
donc la meme, qu'elle vienne de l'un ou de l'autre. Rien n'est enregistre ici.
"""

from datetime import date, datetime, timedelta
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.planning.days import BreakKind, DayFrame, get_frame
from lorakus.core.planning.today import TodayView

KIND: Final[dict[str, BreakKind]] = {
    "repas": "meal",
    "pause": "break",
    "sport": "sport",
    "autre": "other",
}
Said = Literal["aujourd_hui", "demain"]


def _arguments(frame: DayFrame, tz: ZoneInfo, day: Said) -> dict[str, Any]:
    names = {kind: name for name, kind in KIND.items()}

    def hour(moment: datetime | None) -> str:
        return "" if moment is None else f"{moment.astimezone(tz):%H:%M}"

    return {
        "day": day,
        "start": hour(frame.start),
        "end": hour(frame.end),
        "breaks": [
            {"kind": names[p.kind], "start": hour(p.start), "end": hour(p.end)}
            for p in frame.breaks
        ],
    }


async def _card_day(
    session: AsyncSession, frame: DayFrame, tz: ZoneInfo, said: Said, day: date
) -> Said | None:
    """Le jour a ecrire sur la carte. Une plage qui commence apres minuit est celle du
    lendemain ; aucune carte si elle y remplacerait des horaires qu'il a donnes."""
    if frame.start is None or frame.start.astimezone(tz).date() == day:
        return said
    given = await get_frame(session, day)
    if given is not None and given.end is not None and given.end > frame.start:
        return None  # sa nuit continue
    if said == "demain" or await get_frame(session, day + timedelta(days=1)) is not None:
        return None
    return "demain"


async def day_card(
    session: AsyncSession, view: TodayView, tz: ZoneInfo, said: Said = "aujourd_hui"
) -> dict[str, Any] | None:
    """La carte du cadre propose pour le jour de la vue ; None : rien de propose."""
    frame = view.plan.frame
    if frame is None or not frame.proposed:
        return None
    day = await _card_day(session, frame, tz, said, view.day)
    return None if day is None else _arguments(frame, tz, day)


def next_day_card(view: TodayView, tz: ZoneInfo) -> dict[str, Any] | None:
    """Celle du lendemain, quand la vue est celle de la journee en cours et n'a rien a proposer."""
    frame = None if view.following is None else view.following.frame
    if frame is None or not frame.proposed:
        return None
    return _arguments(frame, tz, "demain")
