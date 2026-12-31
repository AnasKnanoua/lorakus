"""La meme carte n'est pas annoncee deux fois dans une reponse (ADR 0040, 2026-12-31)."""

import asyncio
import uuid
from typing import Any, cast

import pytest
import test_chat_tools
import test_projects
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_chat_tools import of, send, use_model
from test_project_progress import PROGRESS, SAAS
from test_projects import project

from lorakus.ai.port import ProviderError
from lorakus.ai.testing import FakeReply
from lorakus_modules.assistant.config import AssistantConfig
from lorakus_modules.assistant.service import CUT_SHORT, NOT_READY, AssistantService

pytestmark = pytest.mark.integration

conversation = test_chat_tools.conversation
owner = test_projects.owner
_assistant_owner = test_chat_tools.owner

NOTE = (PROGRESS, {"project": "SaaS", "text": "La connexion fonctionne"})
WRONG = (PROGRESS, {"project": "Garage", "text": "Fini"})
FIRST = "Je te propose de noter ça. Tu peux confirmer la carte ci-dessous."
SHORT = "Voici ce que je te propose, à confirmer ci-dessous."


def last(client: TestClient, conversation: str) -> dict[str, Any]:
    detail = client.get(f"/api/v1/assistant/conversations/{conversation}").json()
    return detail["messages"][-1]


def play(client: TestClient, conversation: str, *replies: str | FakeReply) -> list[str]:
    """Les morceaux de texte affiches ; le meme texte est enregistre."""
    use_model(client, *replies)
    events = send(client, conversation, "Note-le")
    assert of(events, "done")[0]["status"] == "ok"
    said = [d["text"] for d in of(events, "delta")]
    assert last(client, conversation)["content"] == ("".join(said).strip() or SAVED)
    return said


SAVED = "Voici ce que je te propose."


@pytest.fixture(autouse=True)
def _project(owner: TestClient) -> None:
    project(owner, SAAS)


def test_a_bare_second_announcement_is_not_shown(owner: TestClient, conversation: str) -> None:
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(NOTE,)), SHORT)
    assert "".join(said) == FIRST


@pytest.mark.parametrize(
    "then",
    [
        f"{SHORT} Le DM, c'est pour quel jour ?",
        "Tu peux confirmer ci-dessous, mais il manque la date.",
        "Le DM reste sans date. À confirmer ci-dessous.",  # l'annonce n'est que la fin
        "Voici ce que je",  # s'arrete au milieu d'une forme connue
    ],
)
def test_anything_more_is_shown_whole(owner: TestClient, conversation: str, then: str) -> None:
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(NOTE,)), then)
    assert "".join(said) == f"{FIRST}\n\n{then}"


def test_the_first_announcement_is_always_shown(owner: TestClient, conversation: str) -> None:
    asked = FakeReply("Je regarde.", tool_calls=(NOTE,))
    said = play(owner, conversation, asked, SHORT)
    assert "".join(said) == f"Je regarde.\n\n{SHORT}"
    assert len(said) > 5  # mot a mot : rien n'est retenu
    # Annoncee, mais refusee : aucune carte, donc rien n'est de trop.
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(WRONG,)), SHORT)
    assert SHORT in "".join(said)


def test_another_text_still_arrives_word_by_word(owner: TestClient, conversation: str) -> None:
    then = "Le DM de maths, c'est pour quel jour ?"
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(NOTE,)), then)
    assert said[-3:] == [" quel", " jour", " ?"]


def test_a_go_ahead_after_a_reserve_is_shown(owner: TestClient, conversation: str) -> None:
    wait = FakeReply("Ne confirme pas encore la carte ci-dessous.", tool_calls=(NOTE,))
    said = play(owner, conversation, wait, "Tu peux tout confirmer ci-dessous.")
    assert "".join(said).endswith("Tu peux tout confirmer ci-dessous.")


def test_nothing_is_added_in_its_place(owner: TestClient, conversation: str) -> None:
    """Le refus est deja explique au tour d'avant : le code ne le redit pas."""
    clear = FakeReply("Le projet Garage est introuvable.", tool_calls=(NOTE,))
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(WRONG,)), clear, SHORT)
    assert "".join(said) == f"{FIRST}\n\nLe projet Garage est introuvable."


def test_a_blank_reply_does_not_hide_a_refusal(owner: TestClient, conversation: str) -> None:
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(NOTE, WRONG)), " \n")
    assert NOT_READY in "".join(said)


def test_a_dropped_announcement_does_not_come_back(owner: TestClient, conversation: str) -> None:
    again = FakeReply(SHORT, tool_calls=(WRONG,))
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(NOTE,)), again, "Garage ?")
    assert "".join(said) == f"{FIRST}\n\nGarage ?"


def test_a_cut_text_is_kept(owner: TestClient, conversation: str) -> None:
    cut = FakeReply("Voici ce que", stop_reason="max_tokens")
    said = play(owner, conversation, FakeReply(FIRST, tool_calls=(NOTE,)), cut)
    assert "".join(said) == f"{FIRST}\n\nVoici ce que\n\n{CUT_SHORT}"


@pytest.mark.parametrize("how", ["panne", "client parti"])
def test_a_held_text_is_not_lost_when_the_reply_stops(
    owner: TestClient, conversation: str, how: str
) -> None:
    provider = use_model(owner, FakeReply(FIRST, tool_calls=(NOTE,)), SHORT)
    works = provider.chat_stream
    state = cast(FastAPI, owner.app).state
    user = uuid.UUID(owner.get("/api/v1/auth/me").json()["id"])

    async def stops() -> None:
        held = asyncio.Event()

        async def half(model: str, request: Any) -> Any:
            second, words = bool(provider.calls), 0
            async for event in works(model, request):
                yield event
                words += 1
                if second and words == 3:
                    held.set()
                    if how == "panne":
                        raise ProviderError("unavailable", "panne")
                    await asyncio.sleep(60)

        provider.chat_stream = half  # type: ignore[method-assign]
        service = AssistantService(state.database, state.ai, tools=state.tools)
        turn = await service.start_turn(user, uuid.UUID(conversation), "Note", AssistantConfig())

        async def read() -> None:
            async for _ in service.play(turn):
                pass

        reading = asyncio.create_task(read())
        await held.wait()
        if how == "panne":
            return await reading
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading

    asyncio.run(stops())
    saved = last(owner, conversation)
    assert (saved["content"], saved["status"]) == (f"{FIRST}\n\nVoici ce que", "interrupted")
