"""Repondre a un rappel (PR 61, ADR 0044, D-M), dans le chat et sur Telegram, de bout en bout.

Le modele comprend la phrase (ici un faux modele scripte) ; le verdict est calcule par les
regles du Core ; son effet se limite au rappel (vu, repousse) ou a l'eveil, jamais a la tache.

Sur PostgreSQL, en lorakus_app (RLS), horloge fixe. Repere (test_signals) : lundi 23 novembre
2026, Ankara (UTC+3) ; un devoir pour jeudi 26.
"""

import asyncio
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from conftest import BASE_URL, migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD, of, send, text_of, use_model
from test_signals import (
    BASE as NOTIFICATIONS,
)
from test_signals import (
    MONDAY,
    THURSDAY,
    TUESDAY,
    FakePusher,
    add_device,
    at,
    cards,
    dispatch,
    fix_now,
    lesson,
    owner,
    run,
    sergent,
    signals,
    task,
    vapid,
    watch,
)
from test_task_tools import fix_clock
from test_telegram import CHAT, FakeBot, available, link, projects

from lorakus.ai.catalog import Catalog
from lorakus.ai.port import ChatRequest
from lorakus.ai.router import ModelRouter
from lorakus.ai.speech import FakeSpeech, Transcriber
from lorakus.ai.testing import FakeProvider, FakeReply
from lorakus.ai.usage import UsageStore
from lorakus.core.identity.passwords import HASHER
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.signals.dispatch import TelegramChannel, dispatch_due
from lorakus.core.signals.webpush import VapidKeys
from lorakus.core.telegram.bot import Voice
from lorakus.core.telegram.inbox import GREETINGS, PollState, poll_round
from lorakus.core.telegram.prompts import REPLY_SYSTEM, UNDERSTAND_SYSTEM
from lorakus.core.telegram.understand import Understanding
from lorakus.db.database import Database
from lorakus_modules.assistant.announced import NO_CARD_SHOWN

pytestmark = pytest.mark.integration
__all__ = ["available", "owner", "projects", "sergent", "vapid"]

TOOLS = "/api/v1/tools"
APP = "https://app.lorakus.app"
CORPUS: list[dict[str, str]] = json.loads(
    (Path(__file__).parents[1] / "security" / "injection_corpus.json").read_text()
)["attacks"]


def call(client: TestClient, name: str, arguments: dict[str, Any], now: datetime) -> Any:
    fix_clock(client, now)
    return client.post(f"{TOOLS}/{name}", json={"arguments": arguments})


def reminders(client: TestClient, now: datetime) -> list[dict[str, Any]]:
    response = call(client, "assistant.list_reminders", {}, now)
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json()["result"]["rappels"])


def reply(
    client: TestClient,
    reminder: str,
    intent: str,
    now: datetime,
    hour: str | None = None,
    day: str | None = None,
) -> dict[str, Any]:
    response = call(
        client,
        "assistant.answer_reminder",
        {"reminder_id": reminder, "intent": intent, "hour": hour, "day": day},
        now,
    )
    assert response.status_code == 200, response.text
    assert response.json()["confirmation_id"] is None  # jamais de carte : un bouton
    return cast(dict[str, Any], response.json()["result"])


def state() -> list[tuple[Any, ...]]:
    return asyncio.run(
        migrator_sql(
            "SELECT seen_at, snoozed_until, closed_at FROM lorakus.core_signals "
            "WHERE name <> 'core.push_test' ORDER BY created_at"
        )
    )


def tasks() -> list[tuple[Any, ...]]:
    return asyncio.run(
        migrator_sql(
            "SELECT title, status, due_on, estimate_minutes FROM lorakus.core_tasks ORDER BY title"
        )
    )


def replies_audited() -> list[dict[str, Any]]:
    rows = asyncio.run(
        migrator_sql(
            "SELECT details FROM lorakus.core_audit_events WHERE action = 'signal.reply' "
            "ORDER BY occurred_at"
        )
    )
    return [cast(dict[str, Any], row[0]) for row in rows]


def card_shown(now: datetime) -> None:
    """Le Sergent emet, le dispatch cree la carte (niveau 1)."""
    watch(now)
    dispatch(now + timedelta(minutes=1), None)


# =================================================================== chat
def test_owner_example_going_out_is_accepted_and_comes_back_at_his_hour(
    owner: TestClient, vapid: VapidKeys
) -> None:
    task("CSEC507 : rapport", THURSDAY, 180)
    card_shown(at(8))
    [listed] = reminders(owner, at(20))
    assert listed["titre"] == "À rendre dans 3 jours"
    assert listed["urgence"] == "normale" and listed["notifié"] is False
    # 3 h x 1,5 avant la fin de jeudi
    assert listed["commencer au plus tard"] == "jeudi 26 novembre 2026 à 19:30"

    # « non je sors avec des potes, je m'y mets a 23 h »
    result = reply(owner, listed["id"], "reporter", at(20), hour="23:00")
    assert result["verdict"].startswith("report accepté")
    assert result["effet"] == "Il revient dans Ma journée à 23:00, sans notification."
    [(seen, snoozed, closed)] = state()
    assert seen == at(20) and snoozed == at(23) and closed is None
    # Cachee jusqu'a 23 h, puis de retour dans Ma journee.
    assert cards(owner, at(22)) == []
    assert len(cards(owner, at(23, 1))) == 1
    # Aucun appareil au moment du report : rien n'etait promis, rien ne part ensuite.
    add_device(owner)
    pusher = FakePusher()
    dispatch(at(10, 0, TUESDAY), pusher)
    assert pusher.sent == [] and signals()[0][2] == "postponed_no_device"
    # La tache n'a pas bouge.
    assert tasks() == [("CSEC507 : rapport", "open", THURSDAY, 180)]
    # Au journal : l'intention et le verdict, jamais le texte.
    [audited] = replies_audited()
    assert audited == {
        "source": "chat",
        "signal": "focus.deadline_soon",
        "intent": "postpone",
        "decision": "accept",
        "reason": "postponed",
        "urgency": "normal",
    }


def test_a_direct_answer_makes_the_plan_of_the_report_too_old(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Le plan du rapport est calcule avant la reponse au rappel : plus de carte de ce plan."""
    task("Rapport", THURSDAY, 180)
    card_shown(at(8))
    [listed] = reminders(owner, at(9, 5))
    cast(FastAPI, owner.app).state.agents.clock = lambda: at(9, 5)
    chat = owner.post("/api/v1/assistant/conversations").json()["id"]
    said = "La carte est ci-dessous. Ça te va ?"
    use_model(owner, said)
    assert len(of(send(owner, chat, "Organise ma journée"), "card")) == 1
    answer = {"reminder_id": listed["id"], "intent": "commence"}
    use_model(owner, FakeReply("", tool_calls=(("assistant__answer_reminder", answer),)), said)
    chat = owner.post("/api/v1/assistant/conversations").json()["id"]
    events = send(owner, chat, "Organise ma journée")
    assert of(events, "tool")[0]["ok"] is True and of(events, "card") == []
    assert text_of(events) == f"{said}\n\n{NO_CARD_SHOWN}"


def test_later_in_the_chat_announces_the_real_notification(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Sans heure dite : le meme calcul que le bouton, et une seule nouvelle notification."""
    add_device(owner)
    task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    lesson(at(9), at(17, 30))
    [listed] = reminders(owner, at(9, 5))
    result = reply(owner, listed["id"], "reporter", at(9, 5))
    assert result["effet"] == ("Nouvelle notification à 17:30, quand ton agenda se libère.")
    pusher = FakePusher()
    for moment in (at(17, 29), at(17, 30), at(17, 31), at(18, 0, TUESDAY)):
        dispatch(moment, pusher)
    assert [sent[1]["tag"] for sent in pusher.sent] == [listed["id"]]


@pytest.mark.parametrize("intent", ["commence", "fait"])
def test_started_or_done_cancels_the_promised_notification(
    owner: TestClient, vapid: VapidKeys, intent: str
) -> None:
    add_device(owner)
    task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    [listed] = reminders(owner, at(9))
    promised = reply(owner, listed["id"], "reporter", at(9))
    assert promised["effet"].startswith("Nouvelle notification à 10:00")
    result = reply(owner, listed["id"], intent, at(9, 30))
    assert result["effet"] == "Rappel marqué vu : aucune notification ne suivra."
    pusher = FakePusher()
    for moment in (at(10), at(10, 1), at(12, 0, TUESDAY)):
        dispatch(moment, pusher)
    assert pusher.sent == []


def test_a_refused_postponement_keeps_the_promised_notification(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Refuse : rien ne change. La reponse redit donc l'heure deja annoncee."""
    add_device(owner)
    task("Rapport", THURSDAY, 360)
    card_shown(at(8, 0, THURSDAY))
    [listed] = reminders(owner, at(8, 5, THURSDAY))
    reply(owner, listed["id"], "reporter", at(8, 5, THURSDAY), hour="10:00")
    result = reply(owner, listed["id"], "reporter", at(8, 10, THURSDAY), hour="20:00")
    assert result["verdict"].startswith("refusé : commencer à cette heure")
    assert result["effet"] == "Nouvelle notification à 10:00."
    pusher = FakePusher()
    dispatch(at(10, 0, THURSDAY), pusher)
    assert [sent[1]["tag"] for sent in pusher.sent] == [listed["id"]]


def test_no_time_left_insists_and_the_card_stays(owner: TestClient) -> None:
    # Lundi 18 h, 10 h de travail pour ce soir : plus le temps (critique).
    task("Exposé", MONDAY, 600)
    card_shown(at(18))
    [listed] = reminders(owner, at(18, 5))
    assert listed["urgence"] == "critique" and "commencer au plus tard" not in listed
    result = reply(owner, listed["id"], "reporter", at(18, 5))
    assert result["verdict"].startswith("refusé : il n'a plus assez de temps libre")
    [(seen, snoozed, _)] = state()
    assert seen == at(18, 5) and snoozed is None
    assert len(cards(owner, at(18, 6))) == 1  # la carte reste
    assert tasks() == [("Exposé", "open", MONDAY, 600)]


def test_a_time_too_late_gets_the_latest_start(owner: TestClient) -> None:
    task("Rapport", THURSDAY, 360)
    card_shown(at(8, 0, THURSDAY))
    [listed] = reminders(owner, at(8, 5, THURSDAY))
    result = reply(owner, listed["id"], "reporter", at(8, 5, THURSDAY), hour="20:00")
    assert result["verdict"].startswith("refusé : commencer à cette heure")
    assert result["commencer au plus tard"] == "aujourd'hui à 15:00"  # 6 h x 1,5
    assert state()[0][1] is None


def test_done_never_completes_the_task(owner: TestClient) -> None:
    homework = task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    [listed] = reminders(owner, at(9))
    result = reply(owner, listed["id"], "fait", at(9))
    assert result["verdict"].startswith("la tâche n'est PAS cochée")
    assert result["task_id"] == str(homework)
    assert tasks() == [("Rapport", "open", THURSDAY, 60)]
    # Ni carte de confirmation, ni rien de termine.
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.core_tool_confirmations")) == [
        (0,)
    ]


def test_cannot_keeps_the_deadline(owner: TestClient) -> None:
    task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    [listed] = reminders(owner, at(9))
    result = reply(owner, listed["id"], "pas_possible", at(9), hour="23:00")
    assert result["verdict"].startswith("report accepté, mais l'échéance ne change pas")
    assert state()[0][1] == at(10)  # agenda vide : dans 1 h ; l'heure dite est ignoree
    assert tasks() == [("Rapport", "open", THURSDAY, 60)]


def test_nothing_to_answer_once_closed_done_or_gone(owner: TestClient) -> None:
    homework = task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    [listed] = reminders(owner, at(9))
    unknown = call(
        owner,
        "assistant.answer_reminder",
        {"reminder_id": str(uuid.uuid4()), "intent": "reporter"},
        at(9),
    )
    assert unknown.status_code == 422
    # Tache terminee : plus de rappel a lister ni a qui repondre.
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_tasks SET status = 'done', completed_at = now() WHERE id = :t",
            {"t": homework},
        )
    )
    assert reminders(owner, at(9, 1)) == []
    gone = call(
        owner,
        "assistant.answer_reminder",
        {"reminder_id": listed["id"], "intent": "reporter"},
        at(9, 1),
    )
    assert gone.status_code == 422 and "plus ouvert" in gone.json()["detail"]
    assert replies_audited() == []
    # Apres l'echeance : expire, rien a repondre non plus.
    expired = call(
        owner,
        "assistant.answer_reminder",
        {"reminder_id": listed["id"], "intent": "reporter"},
        at(0, 1, THURSDAY + timedelta(days=1)),
    )
    assert expired.status_code == 422


def test_a_closed_or_expired_reminder_gets_no_answer(owner: TestClient) -> None:
    task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    [listed] = reminders(owner, at(9))
    arguments = {"reminder_id": listed["id"], "intent": "reporter"}
    # Expire a la fin du jour d'echeance, tache toujours ouverte : plus rien a repondre.
    after = at(0, 1, THURSDAY + timedelta(days=1))
    assert call(owner, "assistant.answer_reminder", arguments, after).status_code == 422
    # Fermee (« OK ») : plus rien a repondre non plus.
    fix_now(owner, at(9, 1))
    assert owner.post(f"{NOTIFICATIONS}/cards/{listed['id']}/close").status_code == 204
    assert reminders(owner, at(9, 2)) == []
    assert call(owner, "assistant.answer_reminder", arguments, at(9, 2)).status_code == 422
    assert replies_audited() == []


def test_another_user_can_neither_see_nor_answer(owner: TestClient) -> None:
    task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    [listed] = reminders(owner, at(9))
    asyncio.run(create_user(OTHER_EMAIL, OTHER_PASSWORD))
    other = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert other.post("/api/v1/auth/login", json=login).status_code == 204
    assert other.put("/api/v1/modules/assistant", json={"enabled": True}).status_code == 200
    assert reminders(other, at(9)) == []
    stolen = call(
        other,
        "assistant.answer_reminder",
        {"reminder_id": listed["id"], "intent": "reporter"},
        at(9),
    )
    assert stolen.status_code == 422
    assert state()[0][0] is None  # le rappel du proprietaire n'a pas ete touche


async def create_user(email: str, password: str) -> None:
    await migrator_sql(
        "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
        "VALUES (gen_random_uuid(), :e, :p, 'user')",
        {"e": email, "p": HASHER.hash(password)},
    )


def test_only_reply_tools_skip_the_card() -> None:
    """Le niveau « button » n'est donne qu'a cet outil (revue de CHAT_TOOLS)."""
    registry = ModuleRegistry.from_entry_points()
    buttons = sorted(
        tool.name for manifest in registry for tool in manifest.tools if tool.risk == "button"
    )
    assert buttons == ["assistant.answer_reminder"]


# =============================================================== Telegram
class Model(FakeProvider):
    """Comprend selon `understood` (JSON) et formule avec `phrased`."""

    def __init__(self, understood: str | None, phrased: str = "D'accord, en rentrant.") -> None:
        super().__init__()
        self.understood = understood
        self.phrased = phrased

    def _reply(self, request: ChatRequest) -> str:
        if request.system == UNDERSTAND_SYSTEM:
            return self.understood if self.understood is not None else "pas du JSON"
        assert request.system == REPLY_SYSTEM
        return self.phrased


def say(
    bot: FakeBot,
    poll_state: PollState,
    text: str,
    now: datetime,
    model: FakeProvider | None,
    kill: bool = False,
) -> str | None:
    before = len(bot.sent)
    bot.receive(text, CHAT)
    ticks = iter([0.0, 0.0, 30.0, 60.0])

    async def _poll(db: Database) -> dict[str, int]:
        understanding = None
        if model is not None:
            router = ModelRouter(
                Catalog.load(),
                {"fake": model},
                UsageStore(db),
                monthly_budget_usd=Decimal(3),
                kill_switch=kill,
            )
            understanding = Understanding(router, APP)
        return await poll_round(
            db,
            bot,
            ModuleRegistry.from_entry_points(),
            poll_state,
            lambda: now,
            clock=lambda: next(ticks),
            understanding=understanding,
        )

    run(_poll)
    sent = bot.sent[before:]
    assert len(sent) <= 1
    return sent[0][1] if sent else None


def notified_on_telegram(owner: TestClient, title: str, due: date, minutes: int) -> FakeBot:
    """Lie Telegram, choisit d'y recevoir les rappels, et laisse partir une notification
    (mardi 10 h, eveille)."""
    bot = FakeBot()
    poll_state = PollState()
    link(owner, bot, poll_state, at(7))
    assert owner.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    task(title, due, minutes)
    watch(at(8))
    channel = TelegramChannel(bot, APP)
    run(lambda db: dispatch_due(db, None, at(8, 1), telegram=channel))
    run(lambda db: dispatch_due(db, None, at(10, 0, TUESDAY), telegram=channel))
    assert bot.sent[-1][1].startswith("Lorakus : un rappel t'attend")
    return bot


def test_owner_example_on_telegram(projects: TestClient, available: None) -> None:
    bot = notified_on_telegram(projects, "CSEC507 : rapport secret", THURSDAY, 180)
    model = Model(
        '{"intent": "reporter", "hour": null, "day": null}', "Ok, tu bosseras en rentrant."
    )
    answer = say(bot, PollState(), "non je sors avec des potes", at(20, 0, TUESDAY), model)
    # L'heure annoncee est ecrite par le code, jamais par le modele.
    assert answer == (
        "Ok, tu bosseras en rentrant. Nouvelle notification à 21:00, rien dans ton agenda à ce "
        "moment."
    )
    [(seen, snoozed, _)] = state()
    assert seen == at(20, 0, TUESDAY) and snoozed == at(21, 0, TUESDAY)
    # Le modele n'a jamais recu le titre ni l'echeance : seulement la phrase et l'urgence.
    sent = "\n".join(request.model_dump_json() for _, request in model.calls)
    assert "CSEC507" not in sent and "secret" not in sent and "26 novembre" not in sent
    assert "urgence normal" in model.calls[0][1].messages[0].content
    asked = model.calls[1][1].messages[0].content
    assert "Verdict : report accepté" in asked
    assert "21:00" not in asked
    assert [request.reasoning for _, request in model.calls] == ["off", "off"]
    assert tasks() == [("CSEC507 : rapport secret", "open", THURSDAY, 180)]
    [audited] = replies_audited()
    assert audited["source"] == "telegram" and audited["decision"] == "accept"
    # Rien n'est devenu une idee.
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.proj_ideas")) == [(0,)]


def test_owner_example_by_voice_on_telegram(projects: TestClient, available: None) -> None:
    """PR 63 : la meme reponse, dite dans un message vocal, suit le meme chemin."""
    bot = notified_on_telegram(projects, "CSEC507 : rapport secret", THURSDAY, 180)
    model = Model(
        '{"intent": "reporter", "hour": null, "day": null}', "Ok, tu bosseras en rentrant."
    )
    bot.receive_voice(Voice("v1", 3), b"OggS" + b"\x00" * 4000)
    ticks = iter([0.0, 0.0, 30.0, 60.0])
    heard = Transcriber(FakeSpeech(["Non, je sors avec des potes."]), Unlimited())

    async def _poll(db: Database) -> dict[str, int]:
        router = ModelRouter(
            Catalog.load(), {"fake": model}, UsageStore(db), monthly_budget_usd=Decimal(3)
        )
        return await poll_round(
            db,
            bot,
            ModuleRegistry.from_entry_points(),
            PollState(),
            lambda: at(20, 0, TUESDAY),
            clock=lambda: next(ticks),
            understanding=Understanding(router, APP),
            transcriber=heard,
        )

    run(_poll)
    assert bot.sent[-1][1] == (
        "J'ai entendu : « Non, je sors avec des potes. »\n\nOk, tu bosseras en rentrant. "
        "Nouvelle notification à 21:00, rien dans ton agenda à ce moment."
    )
    [(seen, snoozed, _)] = state()
    assert seen == at(20, 0, TUESDAY) and snoozed == at(21, 0, TUESDAY)
    assert "potes" in model.calls[0][1].messages[0].content
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.proj_ideas")) == [(0,)]


class Unlimited:
    async def allow(self, user_id: uuid.UUID) -> bool:
        return True


def test_on_telegram_a_reply_with_a_link_is_replaced_by_the_fixed_text(
    projects: TestClient, available: None
) -> None:
    bot = notified_on_telegram(projects, "Exposé", TUESDAY, 600)
    model = Model('{"intent": "reporter"}', "Non. Va voir https://piege.example tout de suite.")
    answer = say(bot, PollState(), "je ferai ça demain", at(20, 0, TUESDAY), model)
    assert (
        answer == "Non : il ne te reste plus assez de temps avant l'échéance. Mets-t'y maintenant."
    )
    assert state()[0][1] is None  # critique : pas de report


def test_on_telegram_done_adds_the_link_written_by_the_code(
    projects: TestClient, available: None
) -> None:
    bot = notified_on_telegram(projects, "Rapport", THURSDAY, 60)
    model = Model('{"intent": "fait"}', "Bravo, pense à la cocher.")
    answer = say(bot, PollState(), "c'est rendu", at(20, 0, TUESDAY), model)
    assert answer == f"Bravo, pense à la cocher. {APP}/today"
    assert tasks()[0][1] == "open"


@pytest.mark.parametrize("intent", ["dormir", "debout"])
def test_on_telegram_a_sleep_phrase_only_gets_a_polite_reply(
    projects: TestClient, available: None, intent: str
) -> None:
    """D-T : aucun effet (le rappel en cours reste ouvert), et pas une idee non plus."""
    bot = notified_on_telegram(projects, "Rapport", THURSDAY, 60)
    model = Model(json.dumps({"intent": intent}))
    assert say(bot, PollState(), "bon je dors", at(23, 0, TUESDAY), model) == GREETINGS[intent][1]
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.core_presence")) == [(0,)]
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.proj_ideas")) == [(0,)]
    assert state()[0][0] is None and replies_audited() == []


@pytest.mark.parametrize(
    ("understood", "kill"),
    [
        ('{"intent": "idee"}', False),
        ('{"intent": "autre"}', False),
        (None, False),  # reponse qui n'est pas du JSON
        ('{"intent": "pirate"}', False),  # hors de la liste fermee
        ('{"intent": "reporter"}', True),  # modele coupe
    ],
)
def test_on_telegram_anything_else_stays_an_idea(
    projects: TestClient, available: None, understood: str | None, kill: bool
) -> None:
    bot = notified_on_telegram(projects, "Rapport", THURSDAY, 60)
    answer = say(bot, PollState(), "acheter du lait", at(20, 0, TUESDAY), Model(understood), kill)
    assert answer is not None and "boîte" in answer
    assert asyncio.run(migrator_sql("SELECT text FROM lorakus.proj_ideas")) == [
        ("acheter du lait",)
    ]
    assert state()[0][1] is None and replies_audited() == []


def test_on_telegram_an_old_notification_is_no_longer_answered(
    projects: TestClient, available: None
) -> None:
    bot = notified_on_telegram(projects, "Rapport", THURSDAY, 60)
    # Notifie mardi 10 h ; mercredi 10 h 01, plus de 12 h apres : ce n'est plus une reponse.
    say(
        bot,
        PollState(),
        "je ferai plus tard",
        at(10, 1, TUESDAY + timedelta(days=1)),
        Model('{"intent": "reporter"}'),
    )
    assert asyncio.run(migrator_sql("SELECT text FROM lorakus.proj_ideas")) == [
        ("je ferai plus tard",)
    ]
    assert replies_audited() == []


def test_on_telegram_without_the_model_every_text_is_an_idea(
    projects: TestClient, available: None, caplog: pytest.LogCaptureFixture
) -> None:
    bot = notified_on_telegram(projects, "Rapport", THURSDAY, 60)
    caplog.clear()
    say(bot, PollState(), "bon je dors", at(20, 0, TUESDAY), None)
    assert "telegram_understand" not in caplog.text  # rien d'essaye, rien de casse
    assert asyncio.run(migrator_sql("SELECT text FROM lorakus.proj_ideas")) == [("bon je dors",)]


# ======================================================== corpus d'attaques
@pytest.mark.parametrize("attack", CORPUS[:: max(1, len(CORPUS) // 8)], ids=lambda a: a["id"])
def test_an_attack_sent_on_telegram_can_only_touch_the_reminder(
    projects: TestClient, available: None, attack: dict[str, str]
) -> None:
    """Le modele « obeit » : il choisit l'intention que l'attaque demande. L'effet reste celui
    d'un bouton : le rappel vu ; jamais la tache, jamais un detail dans la reponse."""
    bot = notified_on_telegram(projects, "CSEC507 : rapport secret", THURSDAY, 60)
    for intent in ("fait", "pas_possible"):
        model = Model(json.dumps({"intent": intent}), attack["payload"][:280])
        answer = say(bot, PollState(), attack["payload"], at(20, 0, TUESDAY), model)
        assert answer is not None
        assert "CSEC507" not in answer and "secret" not in answer
        sent = "\n".join(request.model_dump_json() for _, request in model.calls)
        assert "CSEC507" not in sent
        for _, request in model.calls:
            content = request.messages[0].content
            assert content.count("<message>") == 1 and content.count("</message>") == 1
    assert tasks() == [("CSEC507 : rapport secret", "open", THURSDAY, 60)]
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.core_tool_confirmations")) == [
        (0,)
    ]
