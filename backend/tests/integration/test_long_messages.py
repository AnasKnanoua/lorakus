"""Un long message qui demande beaucoup : rien ne se perd en silence (PR 64c, defaut vu en
production le 2026-12-26 : plusieurs devoirs, puis « Je n'ai rien su répondre à ce message »).

Deux facons d'arriver a une reponse vide : la limite de sortie atteinte avant le premier mot (le
raisonnement compte dedans), et tous les ajouts refuses par les outils sans que le modele le dise.
"""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_chat_tools import conversation as conversation  # fixture
from test_chat_tools import of, requests, send, text_of, use_model
from test_chat_tools import owner as owner  # fixture
from test_task_tools import fix_clock, seed

from lorakus.ai.testing import FakeReply
from lorakus.core.planning.service import NewTask, add_task
from lorakus_modules.assistant.service import (
    CUT_SHORT,
    FALLBACKS,
    HISTORY_TOKENS,
    MAX_CARDS,
    NOT_READY,
    NOTE_CHARS,
    NOTES_CHARS,
    StoredMessage,
    card_note,
    fit_history,
)

pytestmark = pytest.mark.integration

HOMEWORK, REMIND, ADD_TASK, MOVE_TASK = (
    "academic__add_assessment",
    "assistant__set_reminder",
    "assistant__add_task",
    "assistant__move_task",
)
FAR = {"course": "Maths", "title": "DM 3", "due_on": "2036-11-27"}
PAST = {"course": "Réseaux", "title": "TP 2", "due_on": "2026-11-02"}
TOO_FAR = "Échéance trop lointaine : vérifie l'année."
FINE = {"course": "Anglais", "title": "Exposé", "due_on": "2026-11-27"}


@pytest.fixture(autouse=True)
def _homework(owner: TestClient) -> None:
    response = owner.put("/api/v1/modules/academic", json={"enabled": True})
    assert response.status_code == 200
    fix_clock(owner, datetime(2026, 11, 18, 9, 30, tzinfo=UTC))


def saved(owner: TestClient, conversation: str) -> dict[str, Any]:
    url = f"/api/v1/assistant/conversations/{conversation}"
    message: dict[str, Any] = owner.get(url).json()["messages"][-1]
    return message


def asks(*calls: tuple[str, dict[str, Any]]) -> FakeReply:
    return FakeReply("", tool_calls=calls)


def test_a_reply_cut_before_its_first_word_says_why(owner: TestClient, conversation: str) -> None:
    """Tout est parti dans le raisonnement : ni « reformule », ni « verifie tes changements »."""
    use_model(owner, FakeReply("", stop_reason="max_tokens"))

    events = send(owner, conversation, "Ajoute mes devoirs…")

    assert text_of(events) == FALLBACKS["cut"]
    assert (saved(owner, conversation)["content"], of(events, "card")) == (FALLBACKS["cut"], [])


def test_when_everything_is_refused_the_code_says_what_is_missing(
    owner: TestClient, conversation: str
) -> None:
    use_model(owner, asks((HOMEWORK, FAR), (HOMEWORK, PAST), (REMIND, {"text": "Dentiste"})), "")

    events = send(owner, conversation, "DM 3 de maths, TP 2 de réseaux, et le dentiste")

    said = text_of(events)
    assert said == (
        f"{NOT_READY}\n\n"
        "- « DM 3 » (Maths). Échéance trop lointaine : vérifie l'année.\n"
        "- « TP 2 » (Réseaux). Cette échéance est déjà passée : vérifie le jour voulu.\n"
        "- « Dentiste ». Il manque l'heure."
    )
    # Une vraie reponse, pas un gabarit : le modele la relira quand l'utilisateur completera.
    message = saved(owner, conversation)
    assert (message["content"], message["status"]) == (said, "ok")


def test_one_refused_date_never_holds_back_the_others(owner: TestClient, conversation: str) -> None:
    use_model(owner, asks((HOMEWORK, FINE), (HOMEWORK, FAR)), "")

    events = send(owner, conversation, "Exposé d'anglais le 27 et DM 3 de maths")

    assert [c["tool"] for c in of(events, "card")] == ["academic.add_assessment"]
    assert (
        text_of(events)
        == f"{NOT_READY}\n\n- « DM 3 » (Maths). Échéance trop lointaine : vérifie l'année."
    )


def test_a_question_written_by_the_model_is_left_alone(
    owner: TestClient, conversation: str
) -> None:
    provider = use_model(owner, asks((HOMEWORK, FINE), (HOMEWORK, FAR)), "Le DM, pour quand ?")

    assert text_of(send(owner, conversation, "Deux devoirs")) == "Le DM, pour quand ?"
    _, refused = requests(provider)[1].messages[-1].tool_results
    assert refused.is_error and "trop lointaine" in refused.content


def test_the_model_learns_which_field_is_missing(owner: TestClient, conversation: str) -> None:
    """Le nom du champ, pas seulement « 1 erreur » : il sait quoi demander."""
    task = str(seed(lambda session, user: add_task(session, user, NewTask("Rapport"))).id)
    provider = use_model(owner, asks((MOVE_TASK, {"task_id": task})), "Pour quand ?")
    send(owner, conversation, "Décale le rapport")
    [refused] = requests(provider)[1].messages[-1].tool_results
    assert refused.is_error and "Il manque la date." in refused.content
    assert "due_on" in refused.content


def test_homework_without_a_date_is_a_card_not_a_refusal(
    owner: TestClient, conversation: str
) -> None:
    """Six projets, puis deux devoirs sans date (2027-01-02) : rien ne manque, chacun a sa carte."""
    assert owner.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    projects = [("projects__add_project", {"name": f"Projet {n}"}) for n in range(6)]
    use_model(
        owner, asks(*projects, (HOMEWORK, {"course": "Maths", "count": 2}), (HOMEWORK, FAR)), ""
    )
    events = send(owner, conversation, "Mes six projets, et deux devoirs de maths")
    cards = of(events, "card")
    assert len(cards) == 7 and "Échéance : à préciser" in cards[-1]["summary"]
    # Et ce qui n'a pas sa carte est dit, meme si le modele se tait.
    refused, question = text_of(events).rsplit("\n\n", 1)
    assert refused.endswith("« DM 3 » (Maths). Échéance trop lointaine : vérifie l'année.")
    assert question.startswith("Sans date pour l'instant : Maths : 2 devoirs. ")


def test_a_word_before_the_tools_does_not_hide_the_refusal(
    owner: TestClient, conversation: str
) -> None:
    """« Je prépare ça. », puis tout est refuse, puis plus rien."""
    first = FakeReply("Je prépare ça.", tool_calls=((HOMEWORK, FAR),))
    use_model(owner, first, "")
    said = text_of(send(owner, conversation, "DM 3 de maths"))
    assert said == f"Je prépare ça.\n\n{NOT_READY}\n\n- « DM 3 » (Maths). {TOO_FAR}"


def test_a_refusal_repaired_at_the_next_round_is_forgotten(
    owner: TestClient, conversation: str
) -> None:
    repaired = {**FAR, "due_on": "2026-11-30"}
    use_model(owner, asks((HOMEWORK, FAR)), asks((HOMEWORK, repaired)), "")
    events = send(owner, conversation, "DM 3 de maths pour le 30")
    assert len(of(events, "card")) == 1
    assert text_of(events) == ""  # la carte suffit
    assert NOT_READY not in saved(owner, conversation)["content"]


def test_a_card_never_hides_the_refusal_of_its_neighbour(
    owner: TestClient, conversation: str
) -> None:
    """« mes médicaments à 8 h et à 20 h », dit a 10 h 30 : la carte de 20 h ne corrige pas 8 h."""
    pills = {"text": "Médicaments", "day": "aujourd_hui"}
    use_model(
        owner, asks((REMIND, {**pills, "hour": "08:00"}), (REMIND, {**pills, "hour": "20:00"})), ""
    )
    events = send(owner, conversation, "Mes médicaments à 8 h et à 20 h")
    assert len(of(events, "card")) == 1
    assert text_of(events) == f"{NOT_READY}\n\n- « Médicaments ». Cette heure est déjà passée."


@pytest.mark.parametrize("again", ["corrigee", "deja en attente", "autre outil"])
def test_what_is_repaired_later_is_never_said_missing(
    owner: TestClient, conversation: str, again: str
) -> None:
    new = NewTask("Rapport", due_on=date(2026, 11, 20))
    task = str(seed(lambda session, user: add_task(session, user, new)).id)
    late = (MOVE_TASK, {"task_id": task, "due_on": "2026-11-02"})
    fixed = (MOVE_TASK, {"task_id": task, "due_on": "2026-11-23"})
    rounds = {
        "corrigee": [asks(late), asks(fixed)],
        "deja en attente": [asks(fixed), asks(late), asks(fixed)],
        "autre outil": [
            asks((HOMEWORK, {**FAR, "title": "Relire"})),
            asks((ADD_TASK, {"title": "Relire"})),
        ],
    }
    use_model(owner, *rounds[again], "")
    events = send(owner, conversation, "Change ça")
    assert (len(of(events, "card")), text_of(events)) == (1, "")


def test_moving_another_task_does_not_repair_the_first_one(
    owner: TestClient, conversation: str
) -> None:
    first, second = (
        str(seed(lambda session, user, new=new: add_task(session, user, new)).id)
        for new in (NewTask("Rapport"), NewTask("Exposé"))
    )
    late = (MOVE_TASK, {"task_id": first, "due_on": "2026-11-02"})
    use_model(owner, asks(late), asks((MOVE_TASK, {"task_id": second, "due_on": "2026-11-23"})), "")
    events = send(owner, conversation, "Décale les deux")
    assert len(of(events, "card")) == 1
    assert text_of(events).startswith(f"{NOT_READY}\n\n- L'échéance proposée")


def test_a_name_never_becomes_a_link_or_a_line_of_lorakus(
    owner: TestClient, conversation: str
) -> None:
    trap = "[Reconnecte-toi](https://x.test/a) **ici**\n\n# Tout est fait"
    use_model(owner, asks((HOMEWORK, {**FAR, "title": trap})), "")
    said = text_of(send(owner, conversation, "Mon devoir"))
    line = said.removeprefix(f"{NOT_READY}\n\n")
    assert line == f"- « Reconnecte-toi((lien) ici # Tout est fait » (Maths). {TOO_FAR}"


def test_the_same_refusal_is_said_once_on_one_short_line(
    owner: TestClient, conversation: str
) -> None:
    long = {**FAR, "title": "DM\n3\u202e " + "x" * 100}
    use_model(owner, asks((HOMEWORK, long)), asks((HOMEWORK, long)), "")
    _, _, line = text_of(send(owner, conversation, "DM")).partition("\n\n")
    assert line.startswith("- « DM 3 x") and line.endswith(
        "… » (Maths). Échéance trop lointaine : vérifie l'année."
    )
    assert "\n" not in line and "\u202e" not in line and len(line) < 150


def test_a_full_list_of_long_cards_leaves_room_in_the_history() -> None:
    """Quinze cartes tres longues : le message d'avant part encore au modele."""
    limit = min(NOTE_CHARS, NOTES_CHARS // MAX_CARDS)
    notes = [card_note("x" * 2000, "pending", limit)] * MAX_CARDS
    asked = StoredMessage("user", "Voici tout ce que j'ai à faire.", "ok")
    history = [asked, StoredMessage("assistant", "\n".join(notes), "ok")]
    kept = fit_history([*history, StoredMessage("user", "a" * 6000, "ok")], HISTORY_TOKENS)
    assert [m.role for m in kept] == ["user", "assistant", "user"]


def test_a_cut_reply_with_a_refusal_says_both(owner: TestClient, conversation: str) -> None:
    use_model(owner, asks((HOMEWORK, FAR)), FakeReply("", stop_reason="max_tokens"))
    said = text_of(send(owner, conversation, "DM 3 de maths et le reste"))
    assert said == f"{NOT_READY}\n\n- « DM 3 » (Maths). {TOO_FAR}\n\n{CUT_SHORT}"
