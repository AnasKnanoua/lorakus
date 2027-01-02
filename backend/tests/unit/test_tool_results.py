"""Un resultat d'outil trop long est raccourci, jamais refuse en entier (`spec.fit`).

Le 2027-01-02 : des 15 taches ouvertes, le plan du jour depassait la limite des outils. Le
modele recevait une erreur a la place de la journee, devoir du soir compris.
"""

from typing import Any

from lorakus.core.tools.spec import MAX_RESULT_CHARS, fit, result_chars


def lines(count: int) -> list[dict[str, Any]]:
    return [{"tache": f"{n} " + "é" * 60} for n in range(count)]


def test_what_fits_is_unchanged() -> None:
    expected = {"jour": "x", "plan": lines(2), "vide": []}
    assert fit({"jour": "x"}, [("plan", lines(2)), ("vide", [])]) == expected


def test_the_first_lists_win_and_what_is_missing_is_counted() -> None:
    lists = [("a_rendre", lines(3)), ("plan", lines(200)), ("reste", lines(50))]
    result = fit({"jour": "x"}, lists)
    assert result_chars(result) <= MAX_RESULT_CHARS
    assert result["a_rendre"] == lines(3)
    shown = len(result["plan"])
    assert 0 < shown < 200 and result["plan"] == lines(200)[:shown]
    assert result["non_montres"] == {"plan": 200 - shown, "reste": 50 - len(result["reste"])}


def test_it_is_filled_as_much_as_possible() -> None:
    result = fit({}, [("plan", lines(200))])
    one_more = {**result, "plan": lines(len(result["plan"]) + 1)}
    assert result_chars(result) <= MAX_RESULT_CHARS < result_chars(one_more) + 250


def test_saying_what_is_missing_never_passes_the_limit() -> None:
    """Les comptes s'ajoutent a la fin : leur place est gardee, meme avec les six listes du plan."""
    names = ["a_rendre", "echeances_proches", "plan", "agenda", "plus_tard", "durees_supposees_1_h"]
    for width in range(1, 120):
        short = [{"t": "x" * width}] * 1000
        result = fit({}, [(name, short) for name in names])
        assert set(result["non_montres"]) == set(names)
        assert result_chars(result) <= MAX_RESULT_CHARS


def test_letters_count_as_the_model_reads_them() -> None:
    """Comptes six ou douze fois, l'arabe et les emojis ne laissaient plus de place au devoir."""
    sizes = {result_chars({"t": letter * 90}) for letter in ("e", "é", "ش", "😀")}
    assert sizes == {len('{"t": ""}') + 90}
