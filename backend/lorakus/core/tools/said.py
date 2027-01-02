"""Ce que le message de l'utilisateur dit d'une carte qui attend (D-AR, ADR 0040).

Une nouvelle carte ne remplace une ancienne que si SON message en donne lui-meme la date et ne dit
RIEN d'autre, du premier au dernier mot : une phrase seule pourrait parler d'un autre devoir,
annonce juste avant. ToolRuntime ne pose meme pas la question quand la reponse vient de lire un
texte (agenda, rapport) : « demain » y serait peut-etre une question. Des regles sur le texte, sans
modele : dans le doute, rien n'est remplace, et deux cartes se voient. Elles ne confirment rien.
"""

import re
import unicodedata
from collections.abc import Collection
from datetime import date
from typing import Final

_DAYS: Final = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
_MONTHS: Final = (
    *("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre"),
    *("octobre", "novembre", "decembre"),
)
_WEEKS_AHEAD: Final = 14  # « vendredi » : celui-ci ou le suivant (« vendredi prochain »)
_NUMBERS: Final = {
    word: number
    for number, word in enumerate(
        ("un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix"), start=1
    )
}
_WORK: Final = (
    r"(?:devoirs?|dm|dst?|tp|td|exos?|exercices?|exposes?|rapports?|projets?|rendus?|quiz|"
    r"examens?|exams?|partiels?|controles?|interros?|interrogations?|tests?|finals?)"
)
# « un autre » l'emporte toujours : c'est un devoir de plus.
_ANOTHER: Final = re.compile(
    r"\b(?:autres?|aussi|encore|en plus|de plus|pas (?:le|la) meme|"
    r"egalement|nouveaux?|nouvelles?|deuxieme|troisieme|"
    r"seconde?|rajoute[rz]?|\d(?:e|eme|nde?))\b"
)
# Le devoir dont il a deja parle (« le devoir », « mon DM »), jamais « un devoir » ni « le 2e ».
_KNOWN_WORK: Final = re.compile(
    rf"\b(?:(?:le|les|ce|cet|cette|ces|du|des|au|aux|mon|ma|mes) |l'){_WORK}\b"
)
_SEVERAL: Final = re.compile(rf"\b(?:les|ces|des|mes) {_WORK}\b")
_ANY_WORK: Final = re.compile(rf"\b{_WORK}\b")
_NAMED_MONTH: Final = rf"(?:{'|'.join(_MONTHS)})(?: 20\d\d)?"
_ANY_DATE: Final = (
    rf"(?:(?:(?:le|ce) )?(?:{'|'.join(_DAYS)})"
    rf"(?: \d{{1,2}}(?:er)?(?: {_NAMED_MONTH})?)?(?: prochain)?|"
    rf"apres[- ]demain|demain|aujourd'hui|ce soir|dans \w+ (?:jours?|semaines?)|"
    rf"\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|(?:le )?\d{{1,2}}(?:er)? {_NAMED_MONTH}|"
    rf"le \d{{1,2}}(?:er)?)(?!\w)"
)
_DATE: Final = re.compile(rf"\b{_ANY_DATE}")
# « pas vendredi », « vendredi non » : il n'en veut pas.
_NOT_THAT: Final = re.compile(rf"\bpas (?:pour )?{_ANY_DATE}|\b{_ANY_DATE} non[ .!;]*$")
# Ce qui peut entourer la date sans parler d'autre chose. Une liste fermee : « montre-moi
# vendredi » ou « deplace le dentiste a vendredi » laissent un mot, donc ne remplacent rien.
_AROUND: Final = re.compile(
    r"\bj'ai (?:dit|confondu|oublie de (?:dire|preciser))\b|\bje (?:voulais dire|me suis trompee?)"
    r"\b|"
    r"\bc'(?:est|etait)\b|\bs'il te plait\b|\b(?:a|pour) (?:le )?rendre\b|"
    r"\b(?:non|oui|ok|plutot|en fait|finalement|pas|pardon|desolee?|erreur|merci|stp|alors|donc|"
    r"ah|bah|ben|euh|mais|pour|ce sera|sera|la date|de|du|en|les?|la|l'|d')(?!\w)"
)
_CORRECTS: Final = re.compile(
    r"\bnon\b|\bplutot\b|\ben fait\b|\bfinalement\b|\bc'est pas\b|\btrompe\b|\berreur\b|"
    rf"\bpas (?:pour )?{_ANY_DATE}"
)
_SENTENCE: Final = re.compile(r"[^.!?;\n]+[.!?;\n]*")


def _plain(text: str) -> str:
    """Minuscules, sans accents, apostrophe droite."""
    flat = unicodedata.normalize("NFD", text.casefold().replace("\u2019", "'"))
    return "".join(c for c in flat if not unicodedata.combining(c))


def _names(sentence: str, day: date, today: date) -> bool:
    """Cette phrase nomme-t-elle ce jour ? « pas vendredi » ne nomme pas vendredi."""
    ahead = (day - today).days
    kept = _NOT_THAT.sub(" ", sentence)
    if re.search(r"\bpas\b", kept):  # « finalement pas le devoir de maths vendredi »
        return False
    weekday = rf"\b{_DAYS[day.weekday()]}\b(?! \d)"  # « vendredi 20 » : le numero decide
    if 0 <= ahead < _WEEKS_AHEAD and re.search(weekday, kept):
        return True
    close = {0: r"\b(?:aujourd'hui|ce soir)\b", 1: r"(?<!apres-)(?<!apres )\bdemain\b"}
    close[2] = r"\bapres[- ]demain\b"
    if ahead in close and re.search(close[ahead], kept):
        return True
    number = rf"0?{day.day}(?:er)?"
    month = _MONTHS[day.month - 1]
    if re.search(rf"\b{number} {month}\b|\b{number}/0?{day.month}\b", kept):
        return True
    # « le 8 » sans mois : le prochain 8.
    others = rf"(?! ?h\b| ?heures?\b|/|\d| (?:{'|'.join(_MONTHS)})\b)"
    if 0 <= ahead <= 31 and re.search(rf"\b(?:le|{_DAYS[day.weekday()]}) {number}\b{others}", kept):
        return True
    for count, unit in re.findall(r"\bdans (\w+) (jours?|semaines?)\b", kept):
        value = int(count) if count.isdecimal() else _NUMBERS.get(count, 1 if count == "une" else 0)
        if value and value * (7 if unit.startswith("semaine") else 1) == ahead:
            return True
    return False


def says_another(text: str | None) -> bool:
    """Parle-t-il d'un de plus (« un autre », « aussi ») ?"""
    return text is not None and _ANOTHER.search(_plain(text)) is not None


def only_a_date(text: str, about: Collection[str]) -> bool:
    """Son message ne fait que dater une chose deja dite (`about` : ses noms) ?"""
    if "?" in text or says_another(text):
        return False
    message = _plain(text)
    # « mes devoirs pour demain » est une question ; « les devoirs, c'est pour demain », non.
    if _SEVERAL.search(message) and not re.search(r"\bc'est\b|\bce sera\b", message):
        return False
    return _DATE.search(message) is not None and _only_the_date(message, about)


def names_it(text: str | None, about: Collection[str]) -> bool:
    """Nomme-t-il la chose elle-meme (« les maths », « le TP 2 ») ?"""
    said = set(re.findall(r"\w+", _plain(text or "")))
    words = {word for name in about for word in re.findall(r"\w+", _plain(name))}
    return any(
        word in said or any(len(s) > 3 and word.startswith(s.rstrip("s")) for s in said)
        for word in words
        if not (_ANY_WORK.fullmatch(word) or word.isdigit())
    )


def _only_the_date(message: str, about: Collection[str]) -> bool:
    """Date, devoir deja connu, son cours et mots de liaison retires, il ne reste rien."""
    left = _DATE.sub(" ", _KNOWN_WORK.sub(" ", message))
    left = _AROUND.sub(" ", left)
    if _ANY_WORK.search(left):  # « devoir de maths mardi » : il en annonce un
        return False
    names = [word for name in about for word in re.findall(r"\w+", _plain(name))]
    return all(
        any(word == name or (len(word) > 3 and name.startswith(word.rstrip("s"))) for name in names)
        for word in re.findall(r"\w+", left)
    )


def gives_date(
    text: str | None, day: date, today: date, *, correcting: bool, about: Collection[str] = ()
) -> bool:
    """Son message donne-t-il cette date, et rien d'autre, a quelque chose qu'il a deja dit ?
    `about` : le cours et le titre de la carte. `correcting` : la meme phrase doit aussi corriger
    (« non, jeudi »), car la carte a deja une date."""
    if text is None or not only_a_date(text, about):
        return False
    return any(
        _names(sentence, day, today) and (not correcting or _CORRECTS.search(sentence) is not None)
        for sentence in _SENTENCE.findall(_plain(text))
    )
