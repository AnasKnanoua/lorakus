"""Une carte annoncee et absente : le modele est relance une seule fois (ADR 0040, 2026-12-30).

Reponse du vrai modele (mesure 52714668224) : « Tu peux confirmer la carte ci-dessous », sans
aucun appel d'outil. L'utilisateur devait tout redire.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
import test_chat_tools
import test_projects
from conftest import migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_chat_tools import of, requests, send, use_model
from test_my_claude import api_key, claude, use
from test_project_progress import PROGRESS, SAAS, texts
from test_projects import LIST, project
from test_task_tools import confirm

from lorakus.ai.port import ChatRequest, ProviderError, StreamEvent, ToolUseEvent
from lorakus.ai.testing import FakeReply
from lorakus_modules.assistant.announced import NO_CARD_SHOWN, SECOND_TRY
from lorakus_modules.assistant.config import AssistantConfig
from lorakus_modules.assistant.service import (
    CUT_SHORT,
    KEY_ANSWERS,
    MAX_CARDS,
    MAX_MODEL_CALLS,
    NOT_READY,
    AssistantService,
)

pytestmark = pytest.mark.integration

conversation = test_chat_tools.conversation
owner = test_projects.owner
_assistant_owner = test_chat_tools.owner

SAID = "J'ai bien avancé sur mon SaaS vidéo : la connexion marche."
READ = FakeReply("", tool_calls=((LIST, {}),))
PROMISED = "Ça avance bien. Tu peux confirmer la carte ci-dessous."
NOTE = (PROGRESS, {"project": "mon SaaS", "text": "La connexion marche"})


def play(
    client: TestClient, conversation: str, message: str, *replies: str | FakeReply
) -> tuple[list[dict[str, Any]], str, Any]:
    provider = use_model(client, *replies)
    events = send(client, conversation, message)
    assert of(events, "done")[0]["status"] == "ok"
    return of(events, "card"), test_chat_tools.text_of(events), provider


def test_the_announced_card_comes_from_a_second_try(owner: TestClient, conversation: str) -> None:
    project(owner, SAAS)
    again = FakeReply("Voici la carte, je recommence.", tool_calls=(NOTE,))
    cards, said, provider = play(owner, conversation, SAID, READ, PROMISED, again)
    [card] = cards
    assert card["tool"] == "projects.add_progress" and "« La connexion marche »" in card["summary"]
    # Le texte de la relance n'est ni affiche ni garde.
    assert said == PROMISED
    detail = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert detail["content"] == PROMISED and len(detail["actions"]) == 2  # lecture, carte
    # Une seule relance : ce qu'il a ecrit, puis la consigne fixe.
    sent = requests(provider)
    assert len(sent) == 3
    assert [(m.role, m.content) for m in sent[-1].messages[-2:]] == [
        ("assistant", PROMISED),
        ("user", SECOND_TRY),
    ]
    assert sent[-1].tool_choice == "auto" and sent[-1].tools == sent[0].tools
    trace = owner.get(
        f"/api/v1/assistant/conversations/{conversation}/messages/{detail['id']}/trace"
    ).json()
    assert trace["model_calls"] == 3  # la relance est comptee
    # Rien n'est note sans son clic.
    assert texts(owner) == []
    assert confirm(owner, card) == 200
    assert texts(owner) == ["La connexion marche"]


def test_the_fixed_sentence_stays_when_the_second_try_gives_nothing(
    owner: TestClient, conversation: str
) -> None:
    project(owner, SAAS)
    for again in ("Voici la carte ci-dessous.", READ):
        cards, said, provider = play(owner, conversation, SAID, PROMISED, again, "Jamais lu.")
        assert cards == [] and said == f"{PROMISED}\n\n{NO_CARD_SHOWN}"
        assert len(requests(provider)) == 2  # jamais une seconde relance


def test_a_refused_second_try_says_why(owner: TestClient, conversation: str) -> None:
    project(owner, SAAS)
    wrong = FakeReply("", tool_calls=((PROGRESS, {"project": "Garage", "text": "Fini"}),))
    cards, said, _ = play(owner, conversation, SAID, PROMISED, wrong)
    assert cards == []
    assert said.startswith(f"{PROMISED}\n\n{NO_CARD_SHOWN}\n\n{NOT_READY}")
    # Une carte sur deux : la carte existe, seul le refus est dit.
    both = FakeReply("", tool_calls=(NOTE, *wrong.tool_calls))
    cards, said, _ = play(owner, conversation, SAID, PROMISED, both)
    assert len(cards) == 1 and NO_CARD_SHOWN not in said and NOT_READY in said


def test_the_second_try_never_acts_nor_reads(owner: TestClient, conversation: str) -> None:
    """Une action directe agit sans carte : elle n'a pas sa place dans une relance."""
    project(owner, SAAS)
    direct = ("assistant__answer_reminder", {"reminder_id": "x", "intent": "fait"})
    again = FakeReply("", tool_calls=(direct, (LIST, {}), ("tools__confirm", {}), NOTE))
    provider = use_model(owner, PROMISED, again)
    events = send(owner, conversation, SAID)
    assert of(events, "tool") == [] and len(of(events, "card")) == 1
    assert test_chat_tools.text_of(events) == PROMISED and len(requests(provider)) == 2


@pytest.mark.parametrize(
    "replies",
    [
        ("Ça avance bien.",),  # aucune carte annoncee
        (FakeReply("", tool_calls=(NOTE,)), PROMISED),  # elle existe
        # Refusee : le modele le sait deja, et doit le dire.
        (FakeReply("", tool_calls=((PROGRESS, {"project": "x", "text": "y"}),)), PROMISED),
        (FakeReply(PROMISED, stop_reason="max_tokens"),),  # reponse coupee : deja dit
        (*[READ] * (MAX_MODEL_CALLS - 1), PROMISED),  # plus d'appel disponible
    ],
)
def test_no_second_try_without_a_missing_card(
    owner: TestClient, conversation: str, replies: tuple[str | FakeReply, ...]
) -> None:
    project(owner, SAAS)
    _, _, provider = play(owner, conversation, SAID, *replies, "Jamais lu.")
    assert len(requests(provider)) == len(replies)


def test_a_question_never_gets_a_second_try(owner: TestClient, conversation: str) -> None:
    """Une annonce recopiee d'un titre piege : il n'a rien demande a changer."""
    project(owner, SAAS)
    again = FakeReply("", tool_calls=(NOTE,))
    cards, said, provider = play(owner, conversation, "J'en suis où ?", READ, PROMISED, again)
    assert cards == [] and said.endswith(NO_CARD_SHOWN) and len(requests(provider)) == 2


def test_the_second_try_keeps_the_limit_of_cards(owner: TestClient, conversation: str) -> None:
    project(owner, SAAS)
    many = tuple(("assistant__add_task", {"title": f"Tâche {n}"}) for n in range(MAX_CARDS + 3))
    cards, _, _ = play(owner, conversation, SAID, PROMISED, FakeReply("", tool_calls=many))
    assert len(cards) == MAX_CARDS


@pytest.mark.parametrize("asked_first", [False, True])
def test_a_failed_second_try_leaves_the_first_reply(
    owner: TestClient, conversation: str, asked_first: bool
) -> None:
    """Panne pendant la relance, meme apres une demande de carte : la reponse reste entiere, ne
    ment pas, et rien d'incomplet n'est propose."""
    project(owner, SAAS)
    provider = use_model(owner, PROMISED, FakeReply("", tool_calls=(NOTE,)))
    works = provider.chat_stream

    async def fails_next(model: str, request: Any) -> Any:
        second = bool(provider.calls)
        async for event in works(model, request):
            if second and isinstance(event, ToolUseEvent):
                if asked_first:
                    yield event
                raise ProviderError("unavailable", "panne")
            yield event

    provider.chat_stream = fails_next  # type: ignore[method-assign]
    events = send(owner, conversation, SAID)
    assert len(requests(provider)) == 2
    assert test_chat_tools.text_of(events) == f"{PROMISED}\n\n{NO_CARD_SHOWN}"
    assert of(events, "done")[0]["status"] == "ok"
    assert asyncio.run(migrator_sql("SELECT 1 FROM lorakus.core_tool_confirmations")) == []


def test_the_last_request_of_a_cut_second_try_is_dropped(
    owner: TestClient, conversation: str
) -> None:
    """Coupee par la limite de sortie : sa derniere demande peut etre incomplete."""
    project(owner, SAAS)
    other = (PROGRESS, {"project": "SaaS", "text": "Phrase coup"})
    again = FakeReply("", tool_calls=(NOTE, other), stop_reason="max_tokens")
    cards, said, _ = play(owner, conversation, SAID, PROMISED, again)
    assert [c["summary"].splitlines()[1] for c in cards] == ["« La connexion marche »"]
    assert said == f"{PROMISED}\n\n{CUT_SHORT}"


def test_leaving_during_the_second_try_keeps_no_false_promise(
    owner: TestClient, conversation: str
) -> None:
    """Telephone verrouille pendant la relance : la reponse relue plus tard ne ment pas."""
    project(owner, SAAS)
    state = cast(FastAPI, owner.app).state
    user = uuid.UUID(owner.get("/api/v1/auth/me").json()["id"])
    provider = use_model(owner, PROMISED, FakeReply("Un instant", tool_calls=(NOTE,)))

    async def leave() -> None:
        service = AssistantService(state.database, state.ai, tools=state.tools)
        turn = await service.start_turn(user, uuid.UUID(conversation), SAID, AssistantConfig())

        started = asyncio.Event()
        works = provider.chat_stream

        async def slow(model: str, request: Any) -> Any:
            if provider.calls:  # la relance prend du temps
                started.set()
                await asyncio.sleep(60)
            async for event in works(model, request):
                yield event

        provider.chat_stream = slow  # type: ignore[method-assign]

        async def read() -> None:
            async for _ in service.play(turn):
                pass

        reading = asyncio.create_task(read())
        await started.wait()
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading

    asyncio.run(leave())
    saved = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert saved["status"] == "interrupted" and saved["actions"] == []
    assert saved["content"] == f"{PROMISED}\n\n{NO_CARD_SHOWN}"


@pytest.mark.parametrize("broken", [False, True])
def test_the_key_taking_over_the_second_try_is_said_and_kept(
    owner: TestClient, conversation: str, broken: bool
) -> None:
    """Une panne de « Mon Claude » pendant la relance : la phrase est gardee, meme si l'appel de la
    cle est coupe avant la fin (page fermee, bogue)."""
    project(owner, SAAS)
    mine, key = claude(PROMISED), api_key(FakeReply("", tool_calls=(NOTE,)))
    first, real = mine.chat_stream, key.chat_stream

    async def once(model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        if mine.calls:
            raise ProviderError("unavailable", "")
        async for event in first(model, request):
            yield event

    async def cut(model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        async for event in real(model, request):
            yield event
            raise RuntimeError("coupe")

    mine.chat_stream = once
    if broken:
        key.chat_stream = cut
    use(owner, mine, key)
    events = send(owner, conversation, SAID)
    detail = owner.get(f"/api/v1/assistant/conversations/{conversation}").json()["messages"][-1]
    assert detail["content"].startswith(PROMISED)
    assert [a["tool"] for a in detail["actions"]] == (
        [KEY_ANSWERS] if broken else [KEY_ANSWERS, "projects.add_progress"]
    )
    if not broken:
        assert [e["tool"] for e in of(events, "tool")] == [KEY_ANSWERS]


def test_the_second_try_stays_with_the_key(owner: TestClient, conversation: str) -> None:
    """La cle a deja pris la place de « Mon Claude » : la relance ne l'attend pas encore."""
    project(owner, SAAS)
    mine = claude("Jamais", fail=ProviderError("unavailable", ""))
    tries: list[str] = []
    real = mine.chat_stream

    def counted(model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        tries.append(model)
        return real(model, request)

    mine.chat_stream = counted
    use(owner, mine, api_key(PROMISED, FakeReply("", tool_calls=(NOTE,))))
    events = send(owner, conversation, SAID)
    assert (len(of(events, "card")), len(of(events, "tool")), len(tries)) == (1, 1, 1)
