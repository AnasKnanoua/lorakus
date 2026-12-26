"""Texte d'une carte de confirmation : ce que l'utilisateur valide est tout ce qui part."""

import pytest

from lorakus.core.tools.runtime import (
    _clean_summary,  # pyright: ignore[reportPrivateUsage]
)
from lorakus.core.tools.spec import MAX_SUMMARY_CHARS, ToolError
from lorakus_modules.assistant.service import NOTE_CHARS, card_note


def test_a_card_is_never_cut() -> None:
    longest = "Créer le projet\n" + "x" * (MAX_SUMMARY_CHARS - 17) + "."
    assert len(longest) == MAX_SUMMARY_CHARS
    assert _clean_summary(longest) == longest
    with pytest.raises(ToolError, match="Trop long"):
        _clean_summary(longest + "!")


def test_a_card_cannot_be_read_backwards() -> None:
    assert _clean_summary("Ajouter : « \u202enap\u2066 \x07» \U0001f469\u200d\U0001f4bb") == (
        "Ajouter : « nap » \U0001f469\u200d\U0001f4bb"  # un emoji compose reste entier
    )


def test_the_note_given_to_the_model_stays_short() -> None:
    note = card_note("Créer\n" + "x" * MAX_SUMMARY_CHARS, "pending")
    assert len(note) < NOTE_CHARS + 120 and note.startswith("[Carte proposée : Créer x")
    assert card_note("Ajouter : « Pain »", "confirmed").startswith(
        "[Carte proposée : Ajouter : « Pain »"
    )
