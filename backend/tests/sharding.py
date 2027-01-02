"""Une part de la suite de tests, pour la repartir sur plusieurs machines (CI).

`pytest --shard 2/3` lance la deuxieme part sur trois. Chaque test va dans une part et une seule,
d'apres son nom : les parts ne dependent ni de l'ordre de collecte, ni de la machine.
"""

from collections.abc import Sequence


def parse(value: str) -> tuple[int, int]:
    """« 2/3 » -> (2, 3)."""
    part, sep, parts = value.partition("/")
    if not (sep and part.isdecimal() and parts.isdecimal() and 1 <= int(part) <= int(parts)):
        raise ValueError(f"part de tests illisible : {value!r} (attendu : 1/3, 2/3 ou 3/3)")
    return int(part), int(parts)


def mine(names: Sequence[str], part: int, parts: int) -> set[str]:
    """Les noms de la part `part`. Tries puis distribues un a un : deux tests voisins, souvent aussi
    lents l'un que l'autre, vont dans deux parts differentes."""
    return set(sorted(set(names))[part - 1 :: parts])
