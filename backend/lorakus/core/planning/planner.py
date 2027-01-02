"""Planificateur de journee (PR 47, 49 et D-AD, ADR 0018) : deterministe, et il PROPOSE.

Des fonctions pures : aucune base, aucun reseau, aucun LLM, aucune horloge cachee. Elles
recoivent l'instant present, le cadre du jour, les creneaux de l'agenda et les taches
ouvertes, et rendent un plan. Rien n'est ecrit nulle part : le plan est recalcule a chaque
lecture (today.py), et l'agenda ne contient jamais que ce que ses sources y ont mis.

Regles, dans l'ordre ou elles s'appliquent :

1. **Fenetre de travail** : la plage que l'utilisateur a donnee pour ce jour (days.py), ou
   celle que Lorakus propose quand il n'a rien dit (proposal.py), a partir de maintenant
   (arrondi au quart d'heure suivant). Sans cadre, ou un jour sans travail : aucune fenetre.
2. **Creneaux libres** : la fenetre moins les creneaux horaires de l'agenda et les pauses du
   cadre (repas, sport...), fusionnes s'ils se touchent. Une journee entiere (ferie,
   anniversaire) n'occupe pas d'heures. Un trou de moins d'un quart d'heure n'est pas un
   creneau.
3. **Quelles taches** : les taches ouvertes qui n'ont pas ete decoupees (on travaille sur
   les etapes, pas sur leur titre ; une tache dont toutes les etapes sont faites n'est pas
   reproposee, il reste a la marquer terminee). Une sous-tache sans echeance prend celle de
   sa tache. Une tache dont les etapes se repartissent (les seances de revision d'un examen,
   spread.py) ne propose que celles de ce jour-la.
4. **Duree** : la duree estimee, sinon 1 h supposee, comme pour les rappels. Les taches dont
   la duree est supposee sont aussi rendues a part, pour que Lorakus le dise.
5. **Ordre** : ce qui est a rendre ce jour-la d'abord, meme avant les retards : il est encore
   temps, et demain ce sera trop tard. Puis l'echeance la plus proche (donc les retards), les
   taches sans echeance a la fin ; a echeance egale, priorite haute d'abord ; puis la plus
   courte ; puis la plus ancienne. Les etapes d'une tache decoupee restent ensemble, dans leur
   ordre.
   Exception : ce qui risque de ne pas etre pret a temps passe avant les retards, quand ceux-ci
   ne lui laissent pas sa place : ce qui est a rendre le lendemain, en entier, et la part du
   jour des autres echeances (leur travail divise par les jours qui restent). Un travail encore
   a temps ne se perd pas pour un travail deja en retard.
6. **Placement** : dans l'ordre, chaque tache prend le premier temps libre. Un bloc dure
   1 h au plus et 30 minutes au moins (ou ce qui reste de la tache) ; un quart d'heure de
   pause suit chaque bloc ; une tache trop longue pour un creneau continue dans le suivant.
   Ce qui ne tient pas dans la fenetre est rendu avec le temps restant, jamais cache.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Final

from lorakus.core.planning.days import DayFrame
from lorakus.core.planning.service import AgendaView, TaskView
from lorakus.core.planning.spread import share_of, steps_for

GRID_MINUTES: Final = 15
MIN_SLOT_MINUTES: Final = 15
MIN_BLOCK_MINUTES: Final = 30
MAX_BLOCK_MINUTES: Final = 60
BREAK_MINUTES: Final = 15
# Duree supposee d'une tache sans estimation : la meme pour le plan et pour les rappels.
ASSUMED_MINUTES: Final = 60


@dataclass(frozen=True)
class Interval:
    """Un intervalle [start, end[ d'instants avec fuseau."""

    start: datetime
    end: datetime

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass(frozen=True)
class Candidate:
    """Une tache a placer, avec ce que le planificateur en retient."""

    task: TaskView
    due_on: date | None  # la sienne, sinon celle de sa tache parente
    minutes: int
    assumed: bool = False  # aucune duree estimee : ASSUMED_MINUTES comptees
    today: bool = False  # la part de ce jour d'une tache repartie : elle compte en entier


@dataclass(frozen=True)
class Block:
    """Un bloc de travail propose pour une tache."""

    task_id: uuid.UUID
    start: datetime
    end: datetime

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass(frozen=True)
class Leftover:
    """Ce qui n'a pas trouve de place aujourd'hui pour une tache."""

    task_id: uuid.UUID
    minutes: int


@dataclass(frozen=True)
class DayPlan:
    frame: DayFrame | None  # donne ou propose (frame.proposed) ; None : rien pour ce jour
    window: Interval | None  # None : pas de cadre, jour sans travail, ou plage finie
    free: tuple[Interval, ...]
    candidates: tuple[Candidate, ...]  # dans l'ordre de placement
    blocks: tuple[Block, ...]  # dans l'ordre chronologique
    leftovers: tuple[Leftover, ...]  # dans l'ordre de placement

    @property
    def planned_minutes(self) -> int:
        return sum(block.minutes for block in self.blocks)

    @property
    def unestimated(self) -> tuple[Candidate, ...]:
        """Les taches dont la duree est supposee, dans l'ordre de placement."""
        return tuple(c for c in self.candidates if c.assumed)


def round_up(moment: datetime, minutes: int = GRID_MINUTES) -> datetime:
    """Le prochain multiple de `minutes` (l'instant lui-meme s'il tombe juste)."""
    floor = moment.replace(second=0, microsecond=0)
    floor -= timedelta(minutes=floor.minute % minutes)
    return floor if floor == moment else floor + timedelta(minutes=minutes)


def work_window(now: datetime, frame: DayFrame | None) -> Interval | None:
    """Ce qu'il reste de la plage de travail du cadre a l'instant `now` ; None sans cadre, un
    jour sans travail, ou une fois la plage finie."""
    if frame is None or frame.start is None or frame.end is None:
        return None
    start = max(frame.start, round_up(now.astimezone(UTC)))
    return Interval(start, frame.end) if start < frame.end else None


def busy_intervals(
    agenda: Sequence[AgendaView], window: Interval, extra: Sequence[Interval] = ()
) -> list[Interval]:
    """Temps occupe : creneaux horaires de l'agenda et plages `extra` (pauses du cadre),
    limites a la fenetre et fusionnes s'ils se touchent."""
    taken = [
        Interval(entry.starts_at, entry.ends_at)
        for entry in agenda
        if entry.starts_at is not None and entry.ends_at is not None
    ]
    clipped = sorted(
        (
            Interval(max(interval.start, window.start), min(interval.end, window.end))
            for interval in [*taken, *extra]
            if interval.start < window.end and interval.end > window.start
        ),
        key=lambda interval: (interval.start, interval.end),
    )
    merged: list[Interval] = []
    for interval in clipped:
        if merged and interval.start <= merged[-1].end:
            merged[-1] = Interval(merged[-1].start, max(merged[-1].end, interval.end))
        else:
            merged.append(interval)
    return merged


def free_slots(window: Interval, busy: Sequence[Interval]) -> list[Interval]:
    """La fenetre moins les intervalles occupes (tries, disjoints), trous trop courts exclus."""
    slots: list[Interval] = []
    cursor = window.start
    for interval in busy:
        slots.append(Interval(cursor, interval.start))
        cursor = interval.end
    slots.append(Interval(cursor, window.end))
    # Un trou vide (deux creneaux qui se suivent, bord de fenetre) tombe avec les trop courts.
    return [slot for slot in slots if slot.minutes >= MIN_SLOT_MINUTES]


def candidates(tasks: Sequence[TaskView], day: date | None = None) -> list[Candidate]:
    """Taches a placer, dans l'ordre de placement (regles 3 a 5). `day` : le jour du plan, dont
    les echeances passent devant ; None : aucun jour, les echeances dans l'ordre des dates."""
    by_id = {task.id: task for task in tasks}
    steps: dict[uuid.UUID, list[TaskView]] = {}
    for task in tasks:
        if task.parent_id is not None and task.status == "open":
            steps.setdefault(task.parent_id, []).append(task)
    later = {step.id for mine in steps.values() for step in mine}  # les etapes d'un autre jour
    for whole, mine in steps.items():
        kept = steps_for(by_id[whole], mine, day) if whole in by_id else mine
        later -= {step.id for step in kept}
    chosen: list[Candidate] = []
    for task in tasks:
        if task.status != "open" or task.subtasks > 0 or task.id in later:
            continue
        parent = by_id.get(task.parent_id) if task.parent_id is not None else None
        due_on = task.due_on if task.due_on is not None else (parent.due_on if parent else None)
        minutes = task.estimate_minutes
        spread = parent is not None and share_of(parent, day) is not None
        chosen.append(
            Candidate(task, due_on, minutes or ASSUMED_MINUTES, assumed=not minutes, today=spread)
        )

    def key(c: Candidate) -> tuple[bool, date, int, int, datetime, str, int, datetime, str]:
        # Les etapes d'une meme tache restent ensemble et dans leur ordre (decoupage, PR 50) :
        # entre elles, ni la plus courte ni la plus ancienne d'abord, mais leur rang.
        parent = by_id.get(c.task.parent_id) if c.task.parent_id is not None else None
        group = parent if parent is not None else c.task
        size = (parent.estimate_minutes or 0) if parent is not None else c.minutes
        return (
            day is None or c.due_on != day,  # a rendre ce jour-la : devant les retards
            c.due_on or date.max,  # sans echeance : a la fin
            group.priority,  # une etape a la priorite de sa tache
            size,
            group.created_at,
            str(group.id),
            c.task.step_number or 0,
            c.task.created_at,
            str(c.task.id),
        )

    return sorted(chosen, key=key)


def place(
    slots: Sequence[Interval], ordered: Sequence[Candidate]
) -> tuple[list[Block], list[Leftover]]:
    """Place les taches dans les creneaux libres (regle 6)."""
    free = list(slots)
    blocks: list[Block] = []
    leftovers: list[Leftover] = []
    pause = timedelta(minutes=BREAK_MINUTES)
    for candidate in ordered:
        remaining = candidate.minutes
        index = 0
        while remaining > 0 and index < len(free):
            slot = free[index]
            length = min(remaining, MAX_BLOCK_MINUTES, slot.minutes)
            # Un bloc trop court pour avancer n'est pas propose, sauf s'il finit la tache.
            if length < min(MIN_BLOCK_MINUTES, remaining):
                index += 1
                continue
            end = slot.start + timedelta(minutes=length)
            blocks.append(Block(candidate.task.id, slot.start, end))
            remaining -= length
            rest = Interval(min(end + pause, slot.end), slot.end)
            if rest.minutes >= MIN_SLOT_MINUTES:
                free[index] = rest
            else:
                del free[index]
        if remaining > 0:
            leftovers.append(Leftover(candidate.task.id, remaining))
    return sorted(blocks, key=lambda block: block.start), leftovers


def pressing(candidate: Candidate, day: date) -> bool:
    """Encore a temps, mais plus pour longtemps : a rendre ce jour-la ou le lendemain."""
    return candidate.due_on is not None and day <= candidate.due_on <= day + timedelta(days=1)


def owed(ordered: Sequence[Candidate], day: date) -> int:
    """Minutes a faire ce jour-la pour que les echeances a venir restent tenables : ce qui
    presse et les seances de ce jour-la en entier et, pour chaque echeance, le travail a rendre
    d'ici la divise par les jours qui restent (au quart d'heure superieur). Les retards n'en font
    pas partie."""
    wanted = sum(c.minutes for c in ordered if pressing(c, day) or c.today)
    ahead = [(c.due_on, c.minutes) for c in ordered if c.due_on is not None and c.due_on >= day]
    total = 0
    for due, minutes in sorted(ahead):
        total += minutes
        days = (due - day).days + 1
        wanted = max(wanted, -(-total // (days * GRID_MINUTES)) * GRID_MINUTES)
    return wanted


def fill(
    slots: Sequence[Interval], ordered: Sequence[Candidate], day: date
) -> tuple[list[Block], list[Leftover]]:
    """Place dans l'ordre ; si les retards ne laissent pas leur part aux echeances a venir,
    cette part passe devant (regle 5)."""
    blocks, leftovers = place(slots, ordered)
    ahead = [c for c in ordered if c.due_on is not None and c.due_on >= day]
    waiting = {left.task_id for left in leftovers}
    keep = {c.task.id for c in ahead}
    left = owed(ordered, day)
    short = left - sum(b.minutes for b in blocks if b.task_id in keep)
    if short <= 0 and not any(c.task.id in waiting and pressing(c, day) for c in ahead):
        return blocks, leftovers
    first: list[Candidate] = []
    taken: dict[uuid.UUID, int] = {}
    for candidate in ahead:
        if left <= 0:
            break
        part = min(candidate.minutes, max(left, MIN_BLOCK_MINUTES))
        first.append(replace(candidate, minutes=part))
        taken[candidate.task.id] = part
        left -= part
    rest = [
        replace(c, minutes=c.minutes - taken[c.task.id]) if c.task.id in taken else c
        for c in ordered
        if taken.get(c.task.id) != c.minutes
    ]
    blocks, parts = place(slots, [*first, *rest])
    missing: dict[uuid.UUID, int] = {}
    for item in parts:
        missing[item.task_id] = missing.get(item.task_id, 0) + item.minutes
    return blocks, [Leftover(i, minutes) for i, minutes in missing.items()]


def plan_day(
    now: datetime,
    frame: DayFrame | None,
    agenda: Sequence[AgendaView],
    tasks: Sequence[TaskView],
) -> DayPlan:
    """Le plan propose pour le jour du cadre `frame`, vu a l'instant `now`."""
    every = tuple(candidates(tasks, None if frame is None else frame.day))
    window = work_window(now, frame)
    if frame is None or window is None:
        everything = tuple(Leftover(c.task.id, c.minutes) for c in every)
        return DayPlan(frame, None, (), every, (), everything)
    pauses = [Interval(p.start, p.end) for p in frame.breaks]
    slots = free_slots(window, busy_intervals(agenda, window, pauses))
    blocks, leftovers = fill(slots, every, frame.day)
    return DayPlan(frame, window, tuple(slots), every, tuple(blocks), tuple(leftovers))
