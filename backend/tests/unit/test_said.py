"""Quand son message complete ou corrige une carte qui attend (D-AR)."""

from datetime import date, timedelta

import pytest

from lorakus.core.tools.said import gives_date, names_it, only_a_date, says_another

TODAY = date(2026, 11, 16)  # lundi
TUESDAY, THURSDAY, FRIDAY = (TODAY + timedelta(days=n) for n in (1, 3, 4))

MATHS = ("Mathématiques", "Devoir")


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("c'est pour vendredi", FRIDAY),
        ("Vendredi.", FRIDAY),
        ("Pour demain", TUESDAY),
        ("après-demain", TODAY + timedelta(days=2)),
        ("le 20", FRIDAY),
        ("C\u2019est le 20 novembre", FRIDAY),
        ("20/11", FRIDAY),
        ("dans 4 jours", FRIDAY),
        ("dans une semaine", TODAY + timedelta(days=7)),
        ("vendredi prochain", FRIDAY + timedelta(days=7)),
        ("le devoir de maths, c'est pour vendredi", FRIDAY),
        ("J'ai oublié de dire, c'est vendredi", FRIDAY),
        ("c'est pour ce vendredi", FRIDAY),
        ("C'est le vendredi 20 novembre.", FRIDAY),
        ("Ah oui pardon. C'est pour vendredi, merci.", FRIDAY),
    ],
)
def test_a_date_said_afterwards_completes(text: str, day: date) -> None:
    assert gives_date(text, day, TODAY, correcting=False, about=MATHS)


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("Non, jeudi", THURSDAY),
        ("plutôt mardi pour les maths", TUESDAY),
        ("c'est pas vendredi, c'est jeudi", THURSDAY),
        ("Non, j'ai dit jeudi", THURSDAY),
        ("en fait le contrôle c'est jeudi", THURSDAY),
    ],
)
def test_a_correction_replaces_a_dated_card(text: str, day: date) -> None:
    assert gives_date(text, day, TODAY, correcting=True, about=MATHS)


@pytest.mark.parametrize(
    "text",
    [
        "Finalement le prof a donné un devoir de maths pour mardi.",
        "En fait j'ai un devoir de maths pour mardi.",
        "Décale le dentiste à 15 h plutôt, et j'ai un devoir de maths pour mardi.",
        "Non c'est bon. J'ai un devoir de maths pour mardi.",
        "Le prof de physique est absent, donc pas vendredi. Devoir de maths pour mardi.",
        "Finalement, devoir de maths mardi",
        "un autre pour mardi",
        "non, un deuxième pour mardi",
        "Un devoir de maths pour mardi aussi",
        "Non, dis-moi plutôt ce que j'ai mardi",
        "C'est quoi mon programme mardi ?",
        "Non, mardi ?",
        "c'est quoi mon programme mardi",
        "en fait montre-moi mardi",
        "montre-moi mon agenda de mardi",
        "rappelle-moi mardi d'appeler le dentiste",
        "non, déplace le dentiste à mardi",
        "le 2ème devoir de maths c'est pour mardi",
        "non, le dernier devoir de maths c'est mardi",
        "non, celui de chimie c'est mardi",
        # Des questions dictees, donc sans « ? ».
        "et mardi",
        "ok et mardi",
        "et jeudi alors, et mardi",
        "Qu'est-ce que j'ai demain. Et mardi",
        # Le reste du message parle d'un autre devoir, ou d'autre chose.
        "J'ai un devoir de maths. C'est pour mardi.",
        "J'ai un devoir de maths pour jeudi. Non, mardi.",
        "J'en ai un de plus. C'est pour mardi.",
        "J'ai encore maths. Pour mardi.",
        "C'est pas le même. C'est pour mardi.",
        "J'ai rendez-vous chez le dentiste. C'est mardi.",
        "Je vois Paul jeudi. Ah non, mardi.",
        "Non, laisse tomber les courses. C'est pour mardi.",
        # Mardi, mais pour dire non.
        "non, c'est pas le mardi 17 novembre",
        "finalement mardi non",
        "finalement pas le devoir de maths mardi",
        "non, mardi 24",
        "",
        "ok merci",
    ],
)
@pytest.mark.parametrize("correcting", [True, False])
def test_a_new_homework_or_another_subject_replaces_nothing(text: str, correcting: bool) -> None:
    assert not gives_date(text, TUESDAY, TODAY, correcting=correcting, about=MATHS)


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("c'est pour vendredi", THURSDAY),  # la date vient d'ailleurs
        ("C'est quoi mon programme demain ?", date(2026, 11, 30)),
        ("pas vendredi", FRIDAY),
        ("à le 20 h", FRIDAY),
        ("le 20 décembre", FRIDAY),
        ("après-demain", TUESDAY),
        ("vendredi", FRIDAY + timedelta(days=14)),
        ("dans 5 jours", FRIDAY),
    ],
)
def test_only_the_date_he_says_counts(text: str, day: date) -> None:
    assert not gives_date(text, day, TODAY, correcting=False, about=MATHS)


def test_a_date_alone_does_not_correct_a_dated_card() -> None:
    assert not gives_date("jeudi", THURSDAY, TODAY, correcting=True)
    assert not gives_date(None, THURSDAY, TODAY, correcting=False)


def test_a_message_that_only_gives_a_date() -> None:
    labels = ["Maths : Devoir"]
    assert only_a_date("Le devoir de maths, c'est pour vendredi", labels)
    assert only_a_date("non, jeudi", labels)
    assert not only_a_date("Le devoir de chimie, c'est pour vendredi", labels)
    assert not only_a_date("j'ai quoi vendredi", labels)
    assert not only_a_date("et demain", labels)
    assert not only_a_date("merci", labels)
    assert only_a_date("Les devoirs de maths, c'est pour vendredi", labels)
    assert not only_a_date("mes devoirs pour demain", labels)  # il veut les lire
    assert not only_a_date("les devoirs de vendredi", labels)


def test_naming_the_homework_itself() -> None:
    assert names_it("non, les maths c'est vendredi", ["Mathématiques", "Devoir"])
    assert not names_it("non, le devoir c'est vendredi", ["Mathématiques", "Devoir"])
    assert not names_it("dans 3 jours", ["Maths", "DM 3"])
    assert not names_it(None, ["Maths"])


def test_one_more() -> None:
    assert says_another("et un autre pour jeudi")
    assert says_another("Encore un devoir")
    assert says_another("j'en ai un de plus")
    assert not says_another("c'est pour jeudi")
    assert not says_another(None)


def test_the_correction_is_in_the_sentence_that_gives_the_date() -> None:
    """Contre une carte datee, un « non » dit a part ne corrige rien : deux cartes."""
    text = "Non merci. C'est pour jeudi."
    assert not gives_date(text, THURSDAY, TODAY, correcting=True)
    assert gives_date(text, THURSDAY, TODAY, correcting=False)
