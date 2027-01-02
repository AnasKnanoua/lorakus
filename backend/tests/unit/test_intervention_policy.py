"""Politique d'intervention (ADR 0042, puis 0044) : chaque regle, puis des semaines simulees.

Horloge fixe. Repere : lundi 23 novembre 2026, Ankara (UTC+3). Aucune plage de travail :
l'urgence et le budget decident (ADR 0044) ; ni le sommeil (D-T) ni un cours (D-X) ne
retiennent rien.
"""

import random
from dataclasses import fields, replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from lorakus.core.account.clock import day_bounds
from lorakus.core.signals.models import FREE_TIME, PLANNED_START
from lorakus.core.signals.policy import (
    DAILY_INVITE_CEILING,
    DAILY_PUSH_BUDGET,
    DAILY_PUSH_CEILING,
    DAILY_START_CEILING,
    INVITE_RECHECK,
    LEVEL1_IGNORED_AFTER,
    NO_CARD_DELAY,
    ON_TIME,
    PENDING_RECHECK,
    REVISION_START,
    SAME_MOMENT,
    START_LATE,
    TEST_SIGNAL,
    USER_REMINDER,
    WEB_PUSH_ONLY,
    Decision,
    SignalState,
    Surroundings,
    decide,
)
from lorakus.core.signals.urgency import NORMAL, Level, Urgency

TZ = ZoneInfo("Europe/Istanbul")
DAY = date(2026, 11, 23)
TUESDAY = DAY + timedelta(days=1)


def at(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=TZ).astimezone(UTC)


SIGNAL = SignalState(
    name="focus.deadline_soon",
    data_class="personal",
    not_before=at(8),
    expires_at=at(0, day=DAY + timedelta(days=4)),
)
CARD = replace(SIGNAL, level1_at=at(8))  # carte montree lundi a 8 h
LATER = at(10, day=TUESDAY)  # mardi 10 h : 26 h plus tard


def urgency(level: Level) -> Urgency:
    return NORMAL if level == "normal" else Urgency(level, free_minutes=60, minutes=60)


def around(
    level: Level = "normal",
    pushes: int = 0,
    devices: int = 1,
    day: date = TUESDAY,
    reserved: int = 0,
    asked: int = 0,
) -> Surroundings:
    return Surroundings(
        next_day_start=day_bounds(day + timedelta(days=1), TZ)[0],
        pushes_today=pushes,
        budget_used=pushes - asked,
        devices=devices,
        reserved_today=reserved,
        urgency=urgency(level),
    )


# ------------------------------------------------------------------- regles
def test_a_new_cause_first_becomes_a_card() -> None:
    assert decide(SIGNAL, around(), at(8)) == Decision("app", "new")


def test_too_early_waits_until_not_before() -> None:
    assert decide(SIGNAL, around(), at(7)) == Decision("wait", "not_yet", at(8))


def test_an_expired_cause_expires() -> None:
    assert decide(CARD, around(), SIGNAL.expires_at) == Decision("expire", "expired")


@pytest.mark.parametrize(
    ("level", "delay", "reason"),
    [
        ("normal", timedelta(hours=24), "ignored_24h"),
        ("high", timedelta(hours=3), "ignored_3h"),
        ("critical", timedelta(0), "critical"),
    ],
)
def test_the_card_has_a_delay_set_by_the_urgency(
    level: Level, delay: timedelta, reason: str
) -> None:
    assert LEVEL1_IGNORED_AFTER[level] == delay
    due = at(8) + delay
    if delay:
        before = decide(CARD, around(level=level), due - timedelta(minutes=1))
        assert before.action == "wait"
        assert before.reason == ("level1_pending_high" if level == "high" else "level1_pending")
    assert decide(CARD, around(level=level), due) == Decision("push", reason)


# ------------------------------------------- exception nommee : le rappel de revision
REVISION = replace(CARD, name="revision.daily_session")


def test_the_list_of_signals_without_card_delay_is_frozen() -> None:
    """Une exception NOMMEE (ADR 0044, D-V) : un signal de plus ici est une decision ecrite.
    Aucun niveau d'urgence n'est assoupli pour elle."""
    assert (
        frozenset(
            {
                "revision.daily_session",
                "core.reminder",
                "core.planned_start",
                "core.free_time",
                "academic.revision_start",
            }
        )
        == NO_CARD_DELAY
    )
    assert {
        "normal": timedelta(hours=24),
        "high": timedelta(hours=3),
        "critical": timedelta(0),
    } == LEVEL1_IGNORED_AFTER


def test_the_revision_reminder_rings_right_after_its_card_and_only_it() -> None:
    assert decide(replace(REVISION, level1_at=None), around(), at(8)) == Decision("app", "new")
    assert decide(REVISION, around(), at(8)) == Decision("push", "chosen_time")
    for name in ("focus.deadline_soon", "focus.briefing", "revision.other", "revision"):
        assert decide(replace(CARD, name=name), around(), at(8)).reason == "level1_pending"


# --------------------------------- exception nommee : le rappel demande (« rappelle-moi »)
ASKED = replace(CARD, name=USER_REMINDER)


def test_the_list_of_signals_outside_the_budget_is_frozen() -> None:
    """Second choix, distinct (D-AA) : hors du budget du jour, pour ce seul nom."""
    assert frozenset({"core.reminder"}) == ON_TIME
    assert ON_TIME <= NO_CARD_DELAY


def test_the_list_of_signals_never_sent_to_telegram_is_frozen() -> None:
    """Troisieme choix (D-AJ, D-AK, D-AQ) : seulement en Web Push, pour ces trois noms."""
    names = {"core.planned_start", "core.free_time", "academic.revision_start"}
    assert frozenset(names) == WEB_PUSH_ONLY


def test_an_asked_reminder_comes_on_time_beyond_the_budget() -> None:
    levels: tuple[Level, ...] = ("normal", "high", "critical")
    for level in levels:
        busy = around(level=level, pushes=DAILY_PUSH_CEILING - 1, reserved=1)
        assert decide(ASKED, busy, at(8)) == Decision("push", "chosen_time")  # jamais critique
        over = around(level=level, pushes=DAILY_PUSH_CEILING)
        assert decide(ASKED, over, at(8)).reason == "ceiling"


def test_out_of_the_list_an_asked_reminder_follows_the_common_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Le choix tient en une ligne : sans ce nom dans ON_TIME, le budget revient."""
    monkeypatch.setattr("lorakus.core.signals.policy.ON_TIME", frozenset[str]())
    assert decide(ASKED, around(pushes=DAILY_PUSH_BUDGET), at(8)).reason == "budget"
    assert decide(ASKED, around(), at(8)) == Decision("push", "chosen_time")


def test_asked_reminders_do_not_silence_the_others() -> None:
    """Hors budget dans les deux sens ; le plafond, lui, les compte."""
    assert decide(CARD, around(pushes=5, asked=3), LATER).action == "push"
    assert decide(CARD, around(pushes=5, asked=2), LATER).reason == "budget"
    full = around(pushes=DAILY_PUSH_CEILING, asked=DAILY_PUSH_CEILING)
    assert decide(CARD, full, LATER).reason == "ceiling"


# ----------------------------------- annonce du debut d'une tache prevue (D-AJ)
START = replace(SIGNAL, name=PLANNED_START, not_before=at(14), expires_at=at(20))
ANNOUNCED = replace(START, level1_at=at(14))


def test_a_planned_start_comes_at_its_hour_and_never_as_critical() -> None:
    assert decide(START, around(), at(13, 59)) == Decision("wait", "not_yet", at(14))
    assert decide(START, around(), at(14)) == Decision("app", "new")
    levels: tuple[Level, ...] = ("normal", "high", "critical")
    for level in levels:
        assert decide(ANNOUNCED, around(level=level), at(14)) == Decision("push", "planned")
    assert decide(replace(ANNOUNCED, level2_done=True), around(), at(14)).reason == "escalated"


def test_a_planned_start_is_on_time_or_not_at_all() -> None:
    """Meme sa carte ne nait plus : « c'est l'heure » serait faux."""
    last = at(14) + START_LATE
    assert decide(START, around(), last - timedelta(seconds=1)).action == "app"
    assert decide(ANNOUNCED, around(), last - timedelta(seconds=1)).action == "push"
    for signal in (START, ANNOUNCED):
        assert decide(signal, around(), last) == Decision("expire", "too_late")
    # Repoussee, son heure est celle de « Plus tard ».
    later = replace(ANNOUNCED, snoozed_until=at(16), seen_at=at(14, 5))
    assert decide(later, around(), at(15)) == Decision("wait", "postponed", at(16))
    assert decide(later, around(), at(16, 9)) == Decision("push", "postponed_due")
    assert decide(later, around(), at(16, 10)) == Decision("expire", "too_late")


def test_planned_starts_and_reminders_never_hold_each_other_back() -> None:
    """Deux plafonds distincts (D-AJ) : chacun plein, l'autre part."""
    full = replace(
        around(level="critical", pushes=DAILY_PUSH_CEILING), starts_today=DAILY_START_CEILING - 1
    )
    assert decide(ANNOUNCED, full, at(14)) == Decision("push", "planned")
    assert decide(CARD, full, LATER).reason == "ceiling"
    many = replace(around(level="critical"), starts_today=DAILY_START_CEILING)
    assert decide(ANNOUNCED, many, at(14)) == Decision("done", "starts_ceiling")
    assert decide(CARD, many, LATER) == Decision("push", "critical")
    assert decide(ASKED, many, LATER) == Decision("push", "chosen_time")
    assert (DAILY_START_CEILING, PLANNED_START in ON_TIME) == (10, False)


# ----------------------------------- une chose proposee pendant le temps libre (D-AK)
INVITATION = replace(CARD, name=FREE_TIME, level1_at=at(14))


def test_an_invitation_leaves_at_once_and_only_once() -> None:
    fresh = replace(INVITATION, level1_at=None)
    assert decide(fresh, around(), at(14)) == Decision("app", "new")
    assert decide(INVITATION, around(), at(14)) == Decision("push", "free_time")
    assert decide(replace(INVITATION, level2_done=True), around(), at(14)).action != "push"


def test_an_invitation_yields_to_any_other_reminder_unless_promised() -> None:
    told = replace(around(), told=True)
    waiting = Decision("wait", "other_reminder", at(14) + INVITE_RECHECK)
    for signal in (INVITATION, replace(INVITATION, level1_at=None)):  # sa carte non plus
        assert decide(signal, told, at(14)) == waiting
    later = replace(INVITATION, snoozed_until=at(16), seen_at=at(14, 5))
    assert decide(later, told, at(15)) == Decision("wait", "postponed", at(16))
    assert decide(later, told, at(16)) == Decision("push", "postponed_due")
    last = at(16) + START_LATE  # l'heure promise, ou rien
    assert decide(later, around(), last - timedelta(seconds=1)).action == "push"
    assert decide(later, around(), last) == Decision("expire", "too_late")


def test_invitations_and_reminders_never_hold_each_other_back() -> None:
    full = replace(
        around(level="critical", pushes=DAILY_PUSH_CEILING),
        starts_today=DAILY_START_CEILING,
        invites_today=DAILY_INVITE_CEILING - 1,
    )
    assert decide(INVITATION, full, at(14)) == Decision("push", "free_time")
    many = replace(around(level="critical"), invites_today=DAILY_INVITE_CEILING)
    assert decide(INVITATION, many, at(14)) == Decision("done", "invites_ceiling")
    assert decide(CARD, many, LATER) == Decision("push", "critical")
    assert decide(ASKED, many, LATER) == Decision("push", "chosen_time")
    assert decide(ANNOUNCED, many, at(14)) == Decision("push", "planned")
    assert (DAILY_INVITE_CEILING, FREE_TIME in ON_TIME) == (3, False)


def test_one_task_gives_one_notification_at_a_time() -> None:
    told = replace(around(), told=True)
    assert decide(START, told, at(14)) == Decision("done", "same_task")
    assert decide(START, told, at(13)).reason == "not_yet"
    # L'annonce partie la premiere : le rappel d'echeance attend une demi-heure, puis part.
    just = replace(around(level="critical"), start_told_at=LATER)
    assert decide(CARD, just, LATER) == Decision("wait", "same_task", LATER + SAME_MOMENT)
    # Une heure promise apres « Plus tard » est tenue.
    promised = replace(CARD, seen_at=at(9), snoozed_until=LATER)
    assert decide(promised, just, LATER) == Decision("push", "postponed_due")


def test_an_asked_reminder_stops_like_any_other() -> None:
    for card in (
        replace(ASKED, closed_at=at(9)),
        replace(ASKED, seen_at=at(9)),
        replace(ASKED, level2_done=True),
    ):
        assert decide(card, around(), at(10)).action == "done"


def test_the_revision_reminder_is_never_critical() -> None:
    """Meme si une urgence critique lui etait donnee : budget et plafond tiennent."""
    levels: tuple[Level, ...] = ("normal", "high", "critical")
    for level in levels:
        full = around(level=level, pushes=DAILY_PUSH_BUDGET)
        assert decide(REVISION, full, at(8)).reason == "budget"
        over = around(level=level, pushes=DAILY_PUSH_CEILING)
        assert decide(REVISION, over, at(8)).reason == "ceiling"
        assert decide(REVISION, around(level=level), at(8)) == Decision("push", "chosen_time")


def test_the_revision_reminder_stops_like_any_other() -> None:
    for card in (
        replace(REVISION, closed_at=at(9)),
        replace(REVISION, seen_at=at(9)),
        replace(REVISION, level2_done=True),
    ):
        assert decide(card, around(), at(10)).action == "done"
    assert decide(REVISION, around(devices=0), at(8)) == Decision("done", "no_device")
    sensitive = replace(REVISION, data_class="sensitive")
    assert decide(sensitive, around(), at(8)) == Decision("done", "sensitive")


def test_a_pending_card_is_looked_at_again_every_hour() -> None:
    # L'urgence change avec le temps : jamais 24 h sans la recalculer.
    decision = decide(CARD, around(), at(9))
    assert decision == Decision("wait", "level1_pending", at(9) + PENDING_RECHECK)


def test_a_critical_cause_rings_right_after_its_card() -> None:
    # La carte est creee, puis le dispatcher redemande aussitot : la notification suit.
    assert decide(SIGNAL, around(level="critical"), at(8)) == Decision("app", "new")
    assert decide(CARD, around(level="critical"), at(8)) == Decision("push", "critical")


@pytest.mark.parametrize(
    "card",
    [
        replace(CARD, closed_at=at(9)),
        replace(CARD, seen_at=at(9)),
        replace(CARD, level2_done=True),
    ],
)
def test_no_escalation_once_the_user_reacted_or_after_one_notification(
    card: SignalState,
) -> None:
    for level in ("normal", "high", "critical"):
        assert decide(card, around(level=level), LATER).action == "done"


# ------------------------------------------------------- « Plus tard » (D-Y)
POSTPONED = replace(CARD, seen_at=at(9), snoozed_until=at(12))


def test_later_gives_one_new_notification_at_its_hour() -> None:
    levels: tuple[Level, ...] = ("normal", "high", "critical")
    for card in (POSTPONED, replace(REVISION, snoozed_until=at(12))):
        for level in levels:
            before = decide(card, around(level=level), at(11, 59))
            assert before == Decision("wait", "postponed", at(12))
            # Sans attendre 24 h, et meme si la carte a ete vue.
            assert decide(card, around(level=level), at(12)) == Decision("push", "postponed_due")
            sent = replace(card, level2_done=True)
            assert decide(sent, around(level=level), at(12, 1)) == Decision("done", "escalated")


def test_a_postponed_reminder_still_stops() -> None:
    assert decide(replace(POSTPONED, closed_at=at(10)), around(), at(12)).reason == "closed"
    assert decide(POSTPONED, around(devices=0), at(12)).reason == "no_device"
    sensitive = replace(POSTPONED, data_class="sensitive")
    assert decide(sensitive, around(), at(12)).reason == "sensitive"
    assert decide(POSTPONED, around(), POSTPONED.expires_at).action == "expire"


def test_a_promise_is_kept_up_to_the_ceiling() -> None:
    """Le budget est verifie quand l'heure est annoncee (postpone.py), pas une seconde fois :
    une urgence partie entre-temps ne fait pas mentir l'ecran. Le plafond, lui, tient."""
    full = around(pushes=DAILY_PUSH_CEILING - 1)
    assert decide(POSTPONED, full, at(12)) == Decision("push", "postponed_due")
    over = around(level="critical", pushes=DAILY_PUSH_CEILING)
    assert decide(POSTPONED, over, at(12)).reason == "ceiling"


def test_a_promised_place_is_kept_from_the_other_reminders() -> None:
    taken = around(pushes=DAILY_PUSH_BUDGET - 1, reserved=1)
    assert decide(CARD, taken, LATER).reason == "budget"
    assert decide(REVISION, taken, LATER).reason == "budget"
    # Celui qui tient la promesse passe, et une urgence critique aussi.
    assert decide(POSTPONED, taken, LATER).action == "push"
    assert decide(CARD, replace(taken, urgency=urgency("critical")), LATER).action == "push"
    assert decide(CARD, around(pushes=1, reserved=1), LATER).action == "push"


def test_nothing_sensitive_and_nothing_without_a_device() -> None:
    sensitive = replace(CARD, data_class="sensitive")
    assert decide(sensitive, around(level="critical"), LATER) == Decision("done", "sensitive")
    assert decide(CARD, around(devices=0), LATER) == Decision("done", "no_device")


@pytest.mark.parametrize("hour", range(24))
def test_no_hour_of_the_day_holds_a_notification(hour: int) -> None:
    """D-T : la nuit comme le jour, une carte ignoree 24 h (ou 3 h) donne sa notification."""
    now = at(hour, day=DAY + timedelta(days=2))
    assert decide(CARD, around(), now) == Decision("push", "ignored_24h")
    assert decide(CARD, around(level="high"), now) == Decision("push", "ignored_3h")


def test_the_policy_is_told_nothing_about_sleep_activity_or_classes() -> None:
    """Liste figee : ce que la politique sait. Y remettre l'eveil, l'activite, une plage
    horaire (D-T) ou le creneau en cours (D-X) serait revenir sur un choix du proprietaire :
    une decision ecrite, pas un parametre de plus."""
    assert {f.name for f in fields(Surroundings)} == {
        "next_day_start",
        "pushes_today",
        "budget_used",
        "devices",
        "reserved_today",
        "urgency",
        # Annonce d'une tache prevue (D-AJ) : son compte, et les autres rappels de sa tache.
        "starts_today",
        "invites_today",
        "told",
        "start_told_at",
        # Premier jour des revisions (D-AQ) : la journee acceptee les annonce deja.
        "planned_until",
    }


def test_three_notifications_a_day_unless_critical() -> None:
    full = around(pushes=DAILY_PUSH_BUDGET)
    assert decide(CARD, full, LATER) == Decision("wait", "budget", full.next_day_start)
    assert decide(CARD, around(pushes=DAILY_PUSH_BUDGET - 1), LATER).action == "push"
    over = around(level="critical", pushes=DAILY_PUSH_BUDGET)
    assert decide(CARD, over, LATER) == Decision("push", "critical")


def test_the_safety_ceiling_has_no_exception() -> None:
    capped = around(level="critical", pushes=DAILY_PUSH_CEILING)
    assert decide(CARD, capped, LATER) == Decision("wait", "ceiling", capped.next_day_start)


def test_never_wait_past_the_expiry() -> None:
    short = replace(CARD, expires_at=LATER + timedelta(minutes=5))
    decision = decide(short, around(pushes=DAILY_PUSH_BUDGET), LATER)
    assert decision == Decision("wait", "budget", short.expires_at)


def test_a_test_notification_goes_now_outside_the_budget() -> None:
    test = replace(SIGNAL, name=TEST_SIGNAL, not_before=at(3))
    assert decide(test, around(pushes=99), at(3)) == Decision("push", "test")
    assert decide(test, around(devices=0), at(3)) == Decision("done", "no_device")
    assert decide(replace(test, level2_done=True), around(), at(3)) == Decision("done", "tested")


# --------------------------------------------------------- semaines simulees
@pytest.mark.parametrize("seed", range(40))
def test_simulated_weeks_never_break_a_rule(seed: int) -> None:
    """Une semaine, toutes les 5 minutes, avec des urgences tirees au hasard et des causes
    nombreuses : jamais deux notifications pour une cause ; jamais plus de 3 par jour sans
    urgence critique, jamais plus de 10 ; jamais avant le delai de la carte ; jamais pour une
    cause expiree, vue ou sensible."""
    rng = random.Random(seed)  # noqa: S311 (tirage de test reproductible)
    start = at(0)
    levels: list[Level] = [rng.choice(["normal", "normal", "high", "critical"]) for _ in range(14)]
    states = [
        replace(
            SIGNAL,
            not_before=start + timedelta(minutes=rng.randrange(0, 4 * 24 * 60)),
            expires_at=start + timedelta(minutes=rng.randrange(5 * 24 * 60, 8 * 24 * 60)),
            data_class=rng.choice(["personal", "personal", "sensitive"]),
        )
        for _ in levels
    ]
    seen_by_user = {i for i in range(len(states)) if rng.random() < 0.3}
    pushes: dict[date, int] = {}
    sent: list[int] = []
    next_check = [s.not_before for s in states]
    done = [False] * len(states)
    now = start
    end = start + timedelta(days=7)
    while now < end:
        today = now.astimezone(TZ).date()
        for i, state in enumerate(states):
            if done[i] or now < next_check[i]:
                continue
            surroundings = Surroundings(
                next_day_start=day_bounds(today + timedelta(days=1), TZ)[0],
                pushes_today=pushes.get(today, 0),
                budget_used=pushes.get(today, 0),
                devices=1,
                urgency=urgency(levels[i]),
            )
            decision = decide(state, surroundings, now)
            if decision.action == "app":
                states[i] = state = replace(state, level1_at=now)
                if i in seen_by_user:
                    states[i] = state = replace(state, seen_at=now + timedelta(hours=1))
                next_check[i] = now
            elif decision.action == "push":
                critical = levels[i] == "critical"
                assert state.level1_at is not None
                assert now >= state.level1_at + LEVEL1_IGNORED_AFTER[levels[i]]
                assert now < state.expires_at and state.data_class != "sensitive"
                assert state.seen_at is None and not state.level2_done
                pushes[today] = pushes.get(today, 0) + 1
                assert pushes[today] <= DAILY_PUSH_CEILING
                assert critical or pushes[today] <= DAILY_PUSH_BUDGET
                states[i] = replace(state, level2_done=True)
                sent.append(i)
                next_check[i] = now
            elif decision.action == "wait":
                assert decision.next_check is not None and decision.next_check > now
                assert decision.next_check <= state.expires_at
                next_check[i] = decision.next_check
            else:
                done[i] = True
        now += timedelta(minutes=5)
    assert len(sent) == len(set(sent))


def test_the_first_day_waits_while_the_plan_still_has_to_speak() -> None:
    card = replace(CARD, name=REVISION_START)
    soon, far = LATER + timedelta(minutes=20), LATER + timedelta(hours=5)
    assert decide(card, around(), LATER).action == "push"
    for until, again in ((soon, soon), (far, LATER + PENDING_RECHECK)):
        planned = replace(around(), planned_until=until)
        assert decide(card, planned, LATER) == Decision("wait", "planned_today", again)
    told = replace(around(), planned_until=LATER)
    assert decide(card, told, LATER) == Decision("done", "planned_today")
    later = replace(card, snoozed_until=at(12))  # « Plus tard » : une heure promise
    assert decide(later, told, LATER) == Decision("push", "postponed_due")
