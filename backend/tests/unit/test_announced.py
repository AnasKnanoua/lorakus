"""Une carte annoncee existe : ce que le code lit dans la reponse du modele (announced.py)."""

import json
import time
from typing import cast

import pytest

from lorakus.core.agents.contract import (
    Confidence,
    ReportStatus,
    SpecialistReport,
    SuggestedAction,
)
from lorakus.core.agents.orchestrator import Consultation
from lorakus_modules.assistant.announced import (
    BARE,
    NO_CARD_SHOWN,
    NO_NEW_CARD,
    already_announced,
    announces_card,
    asks_for_a_change,
    asks_for_a_plan,
    asks_to_confirm_plan,
    asks_when,
    date_question,
    missing_card,
    only_announces,
    plan_card,
    plan_of_reports,
    worth_a_second_try,
)


@pytest.mark.parametrize(
    ("reply", "announced"),
    [
        ("La carte du plan est ci-dessous. Ça te va ?", True),  # le vrai modele, 2026-12-25
        ("Je te propose de le retenir : confirme-le ci-dessous.", True),
        ("Tu peux la confirmer juste en dessous.", True),
        ("Ci-dessous, la carte à valider.", True),
        ("Voici ta nouvelle carte.", True),
        ("La carte de confirmation est affichée.", True),
        ("You can confirm the card below.", True),
        ("Here\u2019s the card.", True),
        ("Je t'ai affiché la carte du plan.", True),
        ("La carte s'affiche sous ce message.", True),
        ("Tu peux confirmer la carte.", True),
        ("La carte est prête, confirme-la.", True),
        ("Je te propose de 18 h à 19 h.", False),
        ("Paie par carte : le lien est ci-dessous.", False),
        ("Aucune carte n'est affichée ci-dessous.", False),
        ("Je n'ai pas de carte à te montrer ci-dessous.", False),
        ("Ta carte étudiant est dans ton sac.", False),
        ("Voici ce que je te propose.", False),
        # Deux phrases sans lien : ni l'une ni l'autre n'annonce une carte.
        ("Prends ta carte de bus. La liste est ci-dessous.", False),
        ("Confirme ta présence. Les horaires sont ci-dessous.", False),
        (NO_CARD_SHOWN, False),
        (NO_NEW_CARD, False),
    ],
)
def test_an_announced_card_is_recognised(reply: str, announced: bool) -> None:
    assert announces_card(reply) is announced


def test_a_plan_waits_for_an_answer_too() -> None:
    assert asks_to_confirm_plan("Le TP 2 de 18 h à 19 h. Ça te va ?")
    assert asks_to_confirm_plan("Confirme ci-dessous.")
    assert not asks_to_confirm_plan("Tu commences par le TP 2, à 18 h.")
    assert not announces_card("Le TP 2 de 18 h à 19 h. Ça te va ?")


def test_the_card_of_a_plan_comes_from_the_tool_result_only() -> None:
    today = {"day": "aujourd_hui", "start": "18:00", "end": "19:00", "breaks": []}
    tomorrow = {**today, "day": "demain"}
    assert plan_card(json.dumps({"cadre_propose": today})) == today
    assert plan_card(json.dumps({"demain": {"cadre_propose": tomorrow}})) == tomorrow
    both = {"cadre_propose": today, "demain": {"cadre_propose": tomorrow}}
    assert plan_card(json.dumps(both)) == today
    for nothing in ("{}", "[]", "texte", json.dumps({"cadre": "x", "demain": {"plan": []}})):
        assert plan_card(nothing) is None


@pytest.mark.parametrize(
    "message",
    [
        "Organise ma journée",
        "Tu peux organiser ma soirée ?",
        "Salut ! Planifie-moi ça.",
        "Propose-moi quand travailler",
        "Fais-moi un planning pour demain",
        "Montre-moi la carte",
        "Non, pas avant 18 h.",
        "Plutôt ce soir.",
        "Je préfère demain matin",
        "Un peu plus tard",
        "Moins de travail, je suis fatigué",
        "Je bosse de 15 h à 3 h",
        "À partir de 20 h, je suis rentré",
        "Plan my day",
        "Not before 6 pm",
        # Sans accents, court, ou en forme de question : comme dans une vraie discussion.
        "plutot ce soir",
        "plus tot",
        "a partir de 18h",
        "prevois ma journée",
        "Moins",
        "Juste une heure",
        "Trop tôt",
        "Trop de travail",
        "Décale à 20h",
        "Commence à 20 h",
        "Je finis à 22 h",
        "entre 14h et 18h",
        "je bosse 15h-3h",
        "Refais le plan",
        "Quand tu peux, organise ma journée",
        "Et pas avant 18 h ?",
    ],
)
def test_he_asks_for_a_plan_or_discusses_it(message: str) -> None:
    assert asks_for_a_plan(message)


@pytest.mark.parametrize(
    "message",
    [
        "C'est quoi mon plan ?",
        "C\u2019est quoi mon plan",
        "Qu'est-ce que je dois faire aujourd'hui ?",
        "Qu'est-ce que tu as prévu de 18 h à 20 h",
        "J'ai quoi à partir de 18 h",
        "Mon plan de ce soir ?",
        "Je travaille plutôt ce soir ?",
        "Programme de demain ?",
        "Comment organiser mes révisions ?",
        "Et ce soir ?",
        "Tu as organisé ma journée ?",
        "Je fais quoi aujourd'hui ?",
        "Ce soir ?",
        "Je finis à quelle heure ?",
        # Une autre action : sa carte n'est pas celle de la journee.
        "Retiens que je préfère réviser le soir",
        "Ajoute la tâche : préparer le TP",
        "Rappelle-moi plus tard",
        "C'est plutôt cool",
        "Oui",
        "Merci",
        "",
    ],
)
def test_a_simple_question_is_not_a_request(message: str) -> None:
    assert not asks_for_a_plan(message)


def test_what_is_missing_from_a_reply() -> None:
    plan = {"day": "aujourd_hui", "start": "18:00", "end": "19:00", "breaks": []}
    said, ask, question = "La carte est ci-dessous.", "Organise ma journée", "Et ce soir ?"
    assert missing_card(said, ask, plan, waiting=False) == plan
    assert missing_card(said, ask, plan, waiting=True) == plan
    assert missing_card(said, question, plan, waiting=False) == NO_CARD_SHOWN
    # Une ancienne carte attend : le silence la ferait confirmer a la place de la nouvelle.
    assert missing_card(said, question, plan, waiting=True) == NO_NEW_CARD
    assert missing_card(said, ask, plan, waiting=True, failed=True) == NO_NEW_CARD
    assert missing_card(said, ask, None, waiting=True, failed=True) == NO_NEW_CARD
    assert missing_card(said, ask, None, waiting=True) is None  # il parle de l'ancienne
    # Elle attend depuis des jours, et il dicte autre chose : promettre sans montrer le perdrait.
    told = "J'ai un TP de physique pour vendredi"
    assert missing_card(said, told, None, waiting=True, old=True) == NO_NEW_CARD
    for work in (
        "J'ai un livre à lire pour vendredi",
        "j'ai un résumé de philo à rendre lundi",
        "Je dois lire le chapitre 3 pour jeudi",
        "il faut lire 30 pages pour vendredi",
        "j'ai une liste de vocabulaire à apprendre",
    ):
        assert missing_card(said, work, None, waiting=True, old=True) == NO_NEW_CARD
    assert missing_card(said, "résume-moi ma semaine", None, waiting=True, old=True) is None
    assert missing_card(said, "Je dois confirmer quoi ?", None, waiting=True, old=True) is None
    assert missing_card(said, ask, None, waiting=False) == NO_CARD_SHOWN
    assert missing_card("Voilà.", ask, plan, waiting=False) is None


@pytest.mark.parametrize("word", ["carte ", "fais ", "confirme ", "de 1 ", "ci-dessous ", "a"])
def test_a_very_long_text_is_read_quickly(word: str) -> None:
    text = word * (64_000 // len(word))
    start = time.perf_counter()
    announces_card(text)
    asks_for_a_plan(text)
    assert time.perf_counter() - start < 1.0


CARD = {"day": "aujourd_hui", "start": "13:30", "end": "15:45", "breaks": []}


def _consulted(
    tool: str = "assistant.set_day", classes: tuple[str, ...] = ("personal",), status: str = "ok"
) -> Consultation:
    report = SpecialistReport(
        status=cast(ReportStatus, status),
        summary="Un plan.",
        confidence=Confidence(level=1, reason="test"),
        suggested_actions=[SuggestedAction(tool=tool, arguments=CARD, why="test")],
    )
    return Consultation("focus", "Sergent", "day_plan", report, 1, data_classes=classes)


@pytest.mark.parametrize(
    "message",
    [
        "Organise ma journée",
        "Organise ma journée.",
        "Tu peux organiser ma journée ?",
        "Salut ! Planifie-moi ma journée, s'il te plaît.",
        "Aide-moi à organiser ma journée",
        "Est-ce que tu peux m'organiser ma journée ?",
        "Planifie aujourd'hui",
        "Fais-moi un planning pour aujourd\u2019hui",
        "Plan my day",
    ],
)
def test_the_plan_of_a_report_is_the_one_he_asks(message: str) -> None:
    assert plan_of_reports(message, [_consulted()]) == CARD


@pytest.mark.parametrize(
    "message",
    [
        # Une question, ou une autre action : aucune demande.
        "C'est quoi mon programme ?",
        "Ajoute du pain",
        # Un autre plan que celui du rapport, calcule pour la journee en cours, sans ses mots.
        "Plutôt ce soir.",
        "Organise ma soirée",
        "Organise ma journée de demain",
        "Organise mon après-midi",
        "Organise mon samedi",
        "Organise ma semaine",
        "Organise ma journée, pas avant 18 h",
        "Organise ma journée, je finis à 20h",
        "Organise ma journée. Moins de travail, je suis fatigué.",
        "Organise ma journée mais plutôt en fin de journée",
        "Plan my evening",
        # Heures en lettres ou floues, contenu, refus, negation, autre objet.
        "Organise ma journée, je pars à dix-huit heures",
        "Organise ma journée, je bosse jusqu'à tard",
        "Organise ma journée après le dîner",
        "Organise ma fin de journée",
        "Organise ma journée sans le TP",
        "Refais mon planning, ça me va pas",
        "Réorganise ma journée",
        "N'organise pas ma journée",
        "Ne planifie rien aujourd'hui",
        "Organise une réunion avec Paul",
        "Planifie mon TP",
        "Organise mes vacances",
        "",
    ],
)
def test_another_plan_than_the_one_of_the_report_needs_the_tool(message: str) -> None:
    assert plan_of_reports(message, [_consulted()]) is None


def test_only_a_report_the_model_reads_can_carry_the_plan() -> None:
    ask = "Organise ma journée"
    assert plan_of_reports(ask, []) is None
    assert plan_of_reports(ask, [_consulted(classes=())]) is None
    assert plan_of_reports(ask, [_consulted(status="timeout")]) is None
    assert plan_of_reports(ask, [_consulted(tool="assistant.delete_task")]) is None
    assert plan_of_reports(ask, [_consulted(status="partial")]) == CARD


@pytest.mark.parametrize(
    ("message", "asks"),
    [
        ("J'ai bien avancé sur mon SaaS : la connexion marche.", True),
        ("Retiens que je révise le soir", True),
        ("Oui, vas-y", True),
        ("Tu peux décaler le DM à vendredi ?", True),
        ("Rappelle-moi le DM quand je rentre", True),
        ("Qu'est-ce que j'ai demain ? Et ajoute le pain", True),
        ("J'ai fini le DM, tu notes ?", True),
        ("Tu me décales le DM à vendredi ?", True),
        ("J'ai fini le DM quand je suis rentré", True),
        ("Salut ! J'ai rendu le TP", True),
        ("Montre-moi mes tâches et ajoute le pain", True),
        ("Organise ma journée", True),
        ("Où en est mon projet Lorakus ?", False),
        ("Salut ! J'en suis où ?", False),
        ("Montre-moi mes tâches", False),
        ("Dis-moi ce que j'ai demain", False),
        ("Tu peux me dire ce que j'ai demain ?", False),
        ("Merci !", False),
        ("Qu\u2019est-ce que j\u2019ai à faire", False),
        ("C'est quoi mon plan ?", False),
        ("J'ai cours demain ?", False),
        ("", False),
    ],
)
def test_only_a_request_is_worth_a_second_try(message: str, asks: bool) -> None:
    assert asks_for_a_change(message) is asks


@pytest.mark.parametrize(
    ("reply", "worth"),
    [
        ("Tu peux confirmer la carte ci-dessous.", True),
        ("Confirme la carte ci-dessous. Ça te va ?", True),
        ("C'est pour quel jour ? Ensuite, tu pourras confirmer la carte ci-dessous.", False),
        ("Confirme ci-dessous. Combien de temps ça t'a pris ?", False),
    ],
)
def test_a_reply_that_waits_for_an_answer_is_not_tried_again(reply: str, worth: bool) -> None:
    assert announces_card(reply)
    assert worth_a_second_try("Ajoute le DM de maths", reply) is worth


SHORT = "Voici ce que je te propose, à confirmer ci-dessous."


@pytest.mark.parametrize(
    ("reply", "bare"),
    [
        (SHORT, True),  # le vrai modele, 2026-12-30
        ("Tu peux la confirmer ci-dessous !", True),
        (" Confirme-les ci-dessous.\n", True),
        ("À confirmer ci-dessous", True),
        (f"{SHORT} C'est pour quel jour ?", False),
        ("Tu peux confirmer ci-dessous ?", False),
        ("Voici ce que je te propose, à confirmer ci-dessous : le TP pour vendredi.", False),
        ("Voici ce que je te propose, à confirmer ci-dessous, sauf le DM.", False),
        ("Il manque la date. Tu peux confirmer ci-dessous.", False),
        ("Voici ce", False),  # coupe : jamais pris pour une annonce entiere
        ("", False),
    ],
)
def test_only_a_whole_bare_announcement_counts(reply: str, bare: bool) -> None:
    assert only_announces(reply) is bare


def test_a_text_is_held_only_while_it_may_be_a_bare_announcement() -> None:
    def held(text: str) -> int:
        """Nombre de caracteres retenus avant d'afficher."""
        return next(
            (n for n in range(1, len(text)) if not only_announces(text[:n], so_far=True)), len(text)
        )

    assert held(SHORT) == len(SHORT)
    assert held("Le DM de maths, c'est pour quand ?") == 1
    assert held("Voici ta semaine") == len("Voici t")
    assert held(f"{SHORT} Et le DM ?") == len(f"{SHORT} E")
    # Chaque forme annonce bien une carte, ou n'apprend rien.
    assert all(announces_card(b) or b == "voici ce que je te propose" for b in BARE)


@pytest.mark.parametrize(
    ("reply", "known"),
    [
        ("Je te propose de noter ça. Tu peux confirmer la carte ci-dessous.", True),
        ("Ne confirme pas encore la carte ci-dessous, je vérifie ton agenda.", False),
        ("Attends avant de confirmer la carte ci-dessous.", False),
        ("Je te montre la carte ci-dessous ?", False),
        ("Je te propose de noter ça.", False),
    ],
)
def test_a_reserve_is_not_an_announcement(reply: str, known: bool) -> None:
    assert already_announced(reply) is known


@pytest.mark.parametrize(
    ("reply", "asked"),
    [
        ("Tout est ci-dessous. C'est pour quand ?", True),
        ("À quelle échéance sont-ils à rendre ?", True),
        ("Tu connais les dates ?", True),
        ("Quel jour ?", True),
        ("Dis-moi la date des devoirs de maths.", True),
        ("Donne-moi les échéances quand tu les as.", True),
        ("Précise la date des devoirs de maths.", True),
        ("Pour les devoirs, dis-moi la date.", True),
        ("Il me faut la date des deux devoirs.", True),
        ("Il me manque les dates :\n- maths ?\n- chimie ?", True),
        ("C'est pour quand :\n- maths ?\n- chimie ?", True),
        ("C'est pour quelle semaine ?", True),
        ("When are they due?", True),
        ("Tu as les dates, ou je les laisse sans date ?", True),
        # Une question sur autre chose, ou une date dont on parle sans la demander.
        ("Je les note sans date, ça te va ?", False),
        ("Je les laisse sans date pour le moment ?", False),
        ("Voici quand travailler :\n- demain, 10 h", False),
        ("Les dates restent à préciser, ça te va ?", False),
        ("Les dates :\n- physique : vendredi\n- maths : à préciser\nÇa te va ?", False),
        ("Dis-moi quand tu veux commencer.", False),
        ("Tu pourras préciser la date plus tard.", False),
        ("Tout est ci-dessous. Ça te va ?", False),
        ("Je les note sans date. Ça te va ?", False),
        ("Les dates restent à préciser.", False),
        ("Tu peux tout confirmer ci-dessous.", False),
        ("", False),
    ],
)
def test_a_date_is_asked_or_not(reply: str, asked: bool) -> None:
    assert asks_when(reply) is asked
    assert (date_question(reply, ["maths : devoir"]) is None) is asked
    assert date_question(reply, []) is None  # rien ne manque


def test_the_forgotten_question_names_what_waits() -> None:
    ask = "C'est pour quand, si tu le sais ?"
    assert date_question("Voilà.", ["maths : 2 devoirs", "TP 2", "TP 2"]) == (
        f"Sans date pour l'instant : maths : 2 devoirs, TP 2. {ask}"
    )
    one_more = date_question("Voilà.", list("abcde"))
    assert one_more == f"Sans date pour l'instant : a, b, c, d et 1 autre. {ask}"
    long = str(date_question("Voilà.", ["a" * 200]))
    assert f" : {'a' * 59}…. " in long and len(long) < 130
    assert " et 2 autres. " in str(date_question("Voilà.", list("abcdef")))
