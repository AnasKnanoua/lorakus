"""Regle des echeances du Sergent (P5) : le signal d'une tache, ecrit par le code."""

import uuid
from datetime import UTC, date, datetime

from lorakus.core.planning.service import TaskView
from lorakus_modules.focus.watch import RULE, SIGNAL, draft, key, started

TODAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 5, tzinfo=UTC)
END = datetime(2026, 11, 26, 21, tzinfo=UTC)


def task(**changes: object) -> TaskView:
    values: dict[str, object] = {
        "id": uuid.UUID(int=1),
        "title": "CSEC507 : rapport",
        "notes": None,
        "status": "open",
        "priority": 2,
        "due_on": date(2026, 11, 26),
        "estimate_minutes": 90,
        "parent_id": None,
        "owner_module": "academic",
        "owner_ref": "a1",
        "source_kind": "user",
        "created_at": NOW,
        "completed_at": None,
        "estimate_source": "user",
    }
    values.update(changes)
    return TaskView(**values)  # type: ignore[arg-type]


def test_the_signal_says_when_with_the_absolute_date() -> None:
    signal = draft(task(), date(2026, 11, 26), TODAY, NOW, END)
    assert signal.name == SIGNAL and signal.kind == "scheduled" and signal.data_class == "personal"
    assert signal.title == "À rendre dans 3 jours"
    assert signal.body == "CSEC507 : rapport · jeudi 26 novembre 2026. Pas encore commencé."
    assert signal.firm_body == (
        "Toujours pas commencé : « CSEC507 : rapport » est à rendre dans 3 jours (jeudi 26 "
        "novembre 2026). Il te faut environ 1 h 30."
    )
    assert signal.rule == RULE and signal.url == "/today"
    assert (signal.not_before, signal.expires_at) == (NOW, END)
    assert signal.subject_ref == f"task:{uuid.UUID(int=1)}"
    assert (
        signal.dedup_key
        == key(task(), date(2026, 11, 26))
        == f"{SIGNAL}:{uuid.UUID(int=1)}:2026-11-26"
    )
    assert [(f.label, f.source, f.measured) for f in signal.facts] == [
        ("Tâche", "Cours", True),
        ("Échéance", "Cours", True),
        ("Avancement", "Planning", True),
        ("Durée estimée", "Planning", True),
    ]


def test_a_closer_deadline_is_stronger() -> None:
    strengths = [draft(task(), date(2026, 11, 23 + d), TODAY, NOW, END).strength for d in range(4)]
    assert strengths == [1.0, 0.75, 0.5, 0.25]
    assert draft(task(), date(2026, 11, 24), TODAY, NOW, END).title == "À rendre demain"
    assert draft(task(), TODAY, TODAY, NOW, END).title == "À rendre aujourd'hui"


def test_an_estimate_by_lorakus_is_shown_as_estimated() -> None:
    signal = draft(task(estimate_source="assistant"), date(2026, 11, 26), TODAY, NOW, END)
    assert signal.facts[3].measured is False
    unknown = draft(
        task(estimate_minutes=None, estimate_source=None), date(2026, 11, 26), TODAY, NOW, END
    )
    assert unknown.facts[3].value == "inconnue"
    assert unknown.firm_body is not None and "Il te faut" not in unknown.firm_body
    personal = draft(task(owner_module=None), date(2026, 11, 26), TODAY, NOW, END)
    assert personal.facts[0].source == "Tâches"


def test_an_exam_says_how_many_sessions_are_left() -> None:
    """Jamais « pas commencé » quand une seance est faite (D-AQ)."""
    spread = {"title": "Maths : Contrôle", "spread_from": TODAY, "subtasks": 4, "open_minutes": 60}
    for left, said, done in (
        (4, "4 séances", "0 séance faite"),
        (3, "3 séances", "1 séance faite"),
        (1, "1 séance", "3 séances faites"),
    ):
        exam = task(**spread, open_subtasks=left)
        assert not started(exam)
        signal = draft(exam, date(2026, 11, 26), TODAY, NOW, END)
        rest = f"Il reste {said} de révision sur 4."
        assert signal.title == "Examen dans 3 jours"
        assert signal.body == f"Maths : Contrôle · jeudi 26 novembre 2026. {rest}"
        assert signal.firm_body == (
            f"« Maths : Contrôle » : dans 3 jours (jeudi 26 novembre 2026). {rest}"
        )
        assert signal.facts[2].value == f"{done} sur 4"
        assert (signal.facts[3].label, signal.facts[3].value) == ("Travail restant", "1 h")
    assert started(task(**spread, open_subtasks=0))


def test_a_task_is_started_once_a_step_is_done() -> None:
    assert not started(task())
    assert not started(task(subtasks=3, open_subtasks=3))
    assert started(task(subtasks=3, open_subtasks=2))


def test_an_exam_whose_sessions_are_all_gone_keeps_its_duration() -> None:
    """Seances toutes supprimees dans le chat : jamais « environ 0 min »."""
    bare = task(spread_from=TODAY, estimate_minutes=240)
    signal = draft(bare, date(2026, 11, 26), TODAY, NOW, END)
    assert bare.minutes_left == 240
    assert signal.title == "À rendre dans 3 jours"
    assert (signal.firm_body or "").endswith("Il te faut environ 4 h.")
    assert (signal.facts[-1].label, signal.facts[-1].value) == ("Durée estimée", "4 h")
