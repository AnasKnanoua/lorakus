"""Lien de la page de révision : https seulement, refus lisibles, jamais le lien dans l'erreur."""

import pytest

from lorakus.core.signals.policy import NO_CARD_DELAY
from lorakus_modules.revision.manifest import manifest
from lorakus_modules.revision.reminder import RULE, days_label
from lorakus_modules.revision.service import SIGNAL, RevisionError, check_url


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        ("https://revisions.example.org/s", "https://revisions.example.org/s"),
        (
            "  https://revisions.example.org/s?j=1#jour-2 ",
            "https://revisions.example.org/s?j=1#jour-2",
        ),
        ("HTTPS://revisions.example.org", "https://revisions.example.org"),
    ],
)
def test_a_https_link_is_kept_as_written(raw: str, kept: str) -> None:
    assert check_url(raw) == kept


@pytest.mark.parametrize(
    "raw",
    [
        "http://secret.example.org",
        "javascript:alert('secret')",
        "data:text/html,secret",
        "//secret.example.org",
        "/revisions/secret",
        "secret.example.org",
        "https:secret.example.org",
        "https:/secret.example.org",
        "https://",
        "https://moi:secret@example.org/",
        "https://example.org\\@secret.example.org",
        "https://example.org/se cret",
        "https://example.org/\nsecret",
        "https://127.0.0.1/secret",
        "https://secret.example.org:99999/",
        "https://example.org/secret" + "x" * 2048,
    ],
)
def test_anything_else_is_refused_without_repeating_it(raw: str) -> None:
    with pytest.raises(RevisionError) as refused:
        check_url(raw)
    assert "secret" not in str(refused.value)


def test_the_module_signal_is_the_named_exception() -> None:
    assert frozenset({SIGNAL}) == NO_CARD_DELAY
    assert [signal.name for signal in manifest.signals_produced] == [SIGNAL]
    assert len(RULE) <= 300


def test_days_are_said_in_words() -> None:
    assert days_label([1, 2, 3, 4, 5, 6, 7]) == "tous les jours"
    assert days_label([5, 1]) == "lundi, vendredi"
