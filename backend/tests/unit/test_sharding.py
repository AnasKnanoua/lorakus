"""La suite repartie en CI : aucun test oublie, aucun joue deux fois."""

import pytest
from sharding import mine, parse

NAMES = [f"tests/a.py::test_{n}[{kind}]" for n in range(50) for kind in ("x", "y")]


@pytest.mark.parametrize("parts", [1, 2, 3, 7, 200])
def test_every_test_is_in_one_part_and_only_one(parts: int) -> None:
    shares = [mine(NAMES, part, parts) for part in range(1, parts + 1)]
    assert sorted(name for share in shares for name in share) == sorted(NAMES)
    assert max(map(len, shares)) - min(map(len, shares)) <= 1


def test_the_order_of_collection_changes_nothing() -> None:
    """Des cas tires d'un ensemble (`set`) ne sont pas collectes dans le meme ordre partout."""
    mixed = NAMES[::-1]
    assert [mine(mixed, part, 3) for part in (1, 2, 3)] == [
        mine(NAMES, part, 3) for part in (1, 2, 3)
    ]


def test_a_part_is_read() -> None:
    assert (parse("1/1"), parse("2/3")) == ((1, 1), (2, 3))


@pytest.mark.parametrize("value", ["", "2", "0/3", "4/3", "1/0", "-1/3", "a/b", "1/3/3"])
def test_a_wrong_part_is_refused(value: str) -> None:
    """Jamais une part vide qui passerait au vert sans rien tester."""
    with pytest.raises(ValueError, match="illisible"):
        parse(value)
