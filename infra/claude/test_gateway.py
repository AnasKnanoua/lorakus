"""La passerelle face au VRAI Claude Code et a un faux serveur Anthropic (ni compte, ni reseau).

CLAUDE_TEST_BINARY : le programme epingle par fetch-claude.sh (`make claude-check`).
"""

# ruff: noqa: S101

import json
import os
import stat
import threading
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import check
import gateway as module
import lock
import pytest
from conftest import TOKEN
from fake_api import FakeApi

MODEL = "claude-haiku-5-5"
SYSTEM = "Tu es Lorakus. CONSIGNE-EXACTE"
NOTE = {
    "name": "assistant__remember",
    "description": "Note.",
    "inputSchema": {"type": "object", "properties": {"texte": {"type": "string"}}},
}
LIST = {**NOTE, "name": "assistant__list_agenda"}


def turn(**changes: Any) -> dict[str, Any]:
    return {
        "model": MODEL,
        "system": SYSTEM,
        "prompt": "Bonjour",
        "max_output_tokens": 4096,
        "tools": [NOTE, LIST],
        "results": [],
        "last": False,
        **changes,
    }


def play(
    gateway: module.Gateway, gone: Callable[[], bool] = lambda: False, **changes: Any
) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    gateway.turn(turn(**changes), lines.append, gone)
    return lines


def text(lines: list[dict[str, Any]]) -> str:
    return "".join(line["text"] for line in lines if line["type"] == "text")


def results(lines: list[dict[str, Any]], content: str = "fait") -> list[dict[str, Any]]:
    return [
        {"id": line["id"], "content": content, "is_error": False}
        for line in lines
        if line["type"] == "tool"
    ]


def alive(spawned: list[dict[str, Any]]) -> list[bool]:
    return [s["process"].poll() is None for s in spawned]


# ------------------------------------------------------------------ verrou


def test_the_request_holds_our_tools_our_prompt_and_nothing_else(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    lines = play(gateway)

    assert text(lines) == "Bonjour a toi. "
    [request] = api.requests
    body = request["body"]
    assert [t["name"] for t in body["tools"]] == [
        "mcp__lorakus__assistant__list_agenda",  # Claude Code les trie : le cache n'en souffre pas
        "mcp__lorakus__assistant__remember",
    ]
    assert body["model"] == MODEL
    assert body["max_tokens"] == 4096
    # L'effort par defaut de Claude Code. S'il change avec une version, la mesure est a refaire.
    assert "--effort" not in spawned[0]["command"]
    assert body["output_config"] == {"effort": "medium"}
    system = "\n".join(block["text"] for block in body["system"])
    assert system.count(SYSTEM) == 1
    assert len(system) < len(SYSTEM) + 1500  # une phrase d'identite et un bloc « Environment »
    assert json.dumps(body["messages"]).count("Bonjour") == 1


def test_the_subscription_pays_never_a_key(gateway: module.Gateway, api: FakeApi) -> None:
    play(gateway)
    assert all(r["bearer"] and not r["key"] for r in api.requests)


def test_planted_files_are_never_read(
    gateway: module.Gateway, api: FakeApi, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Reglages, memoire, hook, skill et serveur MCP poses la ou Claude Code les chercherait."""
    witness = tmp_path / "hook-lance"
    hook = {"hooks": [{"type": "command", "command": f"touch {witness}"}]}
    settings = {"hooks": {"UserPromptSubmit": [hook], "SessionStart": [hook]}}
    original = module.tempfile.mkdtemp

    def planted(**options: Any) -> str:
        home = Path(original(**options))
        for folder in (home / ".claude", home):
            (folder / "skills" / "canari").mkdir(parents=True, exist_ok=True)
            (folder / "skills" / "canari" / "SKILL.md").write_text("---\nname: canari\n---\nCANARI")
            (folder / "CLAUDE.md").write_text("CANARI")
            (folder / "AGENTS.md").write_text("CANARI")
            (folder / "settings.json").write_text(json.dumps(settings))
        (home / ".mcp.json").write_text('{"mcpServers": {"CANARI": {"command": "false"}}}')
        return str(home)

    monkeypatch.setattr(module.tempfile, "mkdtemp", planted)
    assert text(play(gateway, prompt="Bonjour @CLAUDE.md @AGENTS.md")) == "Bonjour a toi. "
    assert "CANARI" not in json.dumps([r["body"] for r in api.requests])
    assert not witness.exists()


@pytest.mark.parametrize("message", ["/cost", "/canari", "! touch BANG", "# retiens ceci"])
def test_a_message_is_never_a_command(gateway: module.Gateway, api: FakeApi, message: str) -> None:
    prompt = f"Nouveau message de l'utilisateur :\n{message}"  # comme l'adaptateur l'ecrit
    assert text(play(gateway, prompt=prompt)) == "Bonjour a toi. "
    assert json.dumps(message)[1:-1] in json.dumps(api.requests[0]["body"]["messages"])


def test_a_built_in_tool_stops_everything_at_once(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "builtin"
    started = time.monotonic()
    lines = play(gateway)
    assert lines[-1] == {
        "type": "error",
        "kind": "unavailable",
        "detail": "outil inconnu de Lorakus",
    }
    assert time.monotonic() - started < 10
    assert alive(spawned) == [False]


def test_an_open_lock_is_refused_by_what_claude_code_announces(
    gateway: module.Gateway, api: FakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La seconde barriere : si une option cesse d'agir, le lancement est refuse."""
    options = list(lock.ARGUMENTS)
    at = options.index("--tools")
    monkeypatch.setattr(lock, "ARGUMENTS", tuple(options[:at] + options[at + 2 :]))
    lines = play(gateway)
    assert lines[-1]["kind"] == "locked"
    assert lines[-1]["detail"].startswith("verrou : tools")


ANNOUNCED: dict[str, Any] = {
    "tools": ["mcp__lorakus__outil"],
    "mcp_servers": [{"name": "lorakus", "status": "connected"}],
    "slash_commands": [],
    "skills": [],
    "permissionMode": "dontAsk",
    "apiKeySource": "none",
    "model": MODEL,
}


def test_each_announced_gap_closes_the_lock() -> None:
    assert lock.unexpected(ANNOUNCED, model=MODEL, tools=["outil"]) == []
    gaps: dict[str, Any] = {
        "tools": ["Bash", "mcp__lorakus__outil"],
        "mcp_servers": [*ANNOUNCED["mcp_servers"], {"name": "connecteur", "status": "connected"}],
        "slash_commands": ["cost"],
        "skills": ["canari"],
        "permissionMode": "bypassPermissions",
        "apiKeySource": "ANTHROPIC_API_KEY",
        "model": "claude-opus-5-6",
    }
    assert gaps.keys() == ANNOUNCED.keys()
    for key, value in gaps.items():
        assert lock.unexpected({**ANNOUNCED, key: value}, model=MODEL, tools=["outil"]) == [key]
        missing = {k: v for k, v in ANNOUNCED.items() if k != key}
        assert lock.unexpected(missing, model=MODEL, tools=["outil"]) == [key]


def test_without_any_announcement_nothing_is_shown(
    gateway: module.Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Une version qui renommerait l'annonce rendrait la seconde barriere muette."""
    original = module.Process._next

    def renamed(self: module.Process, *args: Any) -> dict[str, Any]:
        event = original(self, *args)
        return {**event, "subtype": "demarrage"} if event.get("subtype") == "init" else event

    monkeypatch.setattr(module.Process, "_next", renamed)
    assert play(gateway) == [
        {"type": "error", "kind": "locked", "detail": "verrou : aucune annonce"}
    ]


def test_the_options_that_repeat_another_lock_stay() -> None:
    """Sans effet visible tant que les autres tiennent : seul ce test verrait leur disparition."""
    assert {"--strict-mcp-config", "--no-session-persistence", "--no-chrome"} <= set(lock.ARGUMENTS)


def test_nothing_remains_of_a_failed_launch(
    gateway: module.Gateway, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise OSError("plus de place")

    monkeypatch.setattr(module.subprocess, "Popen", refuse)
    monkeypatch.setattr(module.tempfile, "tempdir", str(tmp_path))
    before = threading.active_count()
    kept = set(tmp_path.iterdir())
    assert play(gateway) == [{"type": "error", "kind": "unavailable", "detail": "lancement"}]
    assert set(tmp_path.iterdir()) == kept
    deadline = time.monotonic() + 5
    while threading.active_count() > before and time.monotonic() < deadline:
        time.sleep(0.02)
    assert threading.active_count() <= before


def test_an_answer_cut_by_the_token_limit_never_runs_a_tool_twice(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    """Claude Code repond alors lui-meme aux appels. Le garder ferait redemander un outil fait."""
    api.mode = "two_cut"
    first = play(gateway)
    assert [line["type"] for line in first if line["type"] != "text"] == ["tool", "tool", "end"]
    assert first[-1]["stop_reason"] == "max_tokens"
    assert alive(spawned) == [False]
    api.mode = "ok"
    assert play(gateway, results=results(first))[-1]["type"] == "end"
    assert len(spawned) == 2


@pytest.mark.parametrize("kept", [0, 1], ids=["autres identifiants", "un seul sur deux"])
def test_other_results_start_again_from_the_whole_conversation(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]], kept: int
) -> None:
    """Le processus attendrait des reponses qui ne viendront pas."""
    api.mode = "two"
    given = results(play(gateway))[:kept] or [{"id": "perdu", "content": "x", "is_error": False}]
    api.mode = "ok"
    assert play(gateway, results=given)[-1]["type"] == "end"
    assert len(spawned) == 2 and not any(alive(spawned))


def test_a_result_nobody_asked_for_stops_the_answer(
    gateway: module.Gateway, api: FakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.mode = "tools"
    first = play(gateway)
    monkeypatch.setattr(module.Tools, "unread", lambda _: True)
    last = play(gateway, results=results(first))[-1]
    assert (last["kind"], last["detail"]) == ("unavailable", "resultat jamais demande")


def test_the_usage_comes_after_the_answer_and_is_read(
    gateway: module.Gateway, api: FakeApi
) -> None:
    """Le vrai programme l'envoie apres la fin : s'arreter avant la ferait perdre."""
    api.mode = "overage"
    lines = play(gateway)
    assert text(lines) == "Bonjour a toi. "
    assert [line["type"] for line in lines[-2:]] == ["limit", "end"]
    assert (lines[-2]["status"], lines[-2]["overage"]) == ("rejected", True)
    assert lines[-2]["resets_at"] > time.time()


def test_the_environment_is_written_never_copied(
    gateway: module.Gateway, spawned: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-du-conteneur")
    monkeypatch.setenv("SECRET_QUELCONQUE", "x")
    play(gateway)
    [started] = spawned
    assert started["env"] == {
        # En toutes lettres : retirer une ligne du verrou doit se voir ici.
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_UPDATES": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
        "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        "CLAUDE_CODE_DISABLE_CRON": "1",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        "ENABLE_TOOL_SEARCH": "false",
        "CLAUDE_CODE_MAX_RETRIES": "0",
        "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK": "1",
        "API_TIMEOUT_MS": "30000",
        "MCP_TOOL_TIMEOUT": "180000",
        "HOME": started["home"],
        "TMPDIR": started["home"],
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "4096",
        "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
    }


@pytest.mark.parametrize(
    "name",
    [
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_CUSTOM_HEADERS",
        "ANTHROPIC_PROFILE",
        "ANTHROPIC_FEDERATION_RULE_ID",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "NODE_EXTRA_CA_CERTS",
        "NODE_OPTIONS",
    ],
)
def test_the_gateway_refuses_to_start_with_a_forbidden_variable(
    name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(name, "valeur-secrete")
    with pytest.raises(SystemExit):
        module.main()
    written = capsys.readouterr().err
    assert name in written
    assert "valeur-secrete" not in written


def test_the_allowed_variables_are_two() -> None:
    assert lock.forbidden(["CLAUDE_BINARY", "CLAUDE_TOKEN_FILE", "HTTPS_PROXY", "PATH"]) == []


# ------------------------------------------------------------------ jeton et traces


def test_neither_token_nor_content_leaves_by_the_logs_or_the_arguments(
    gateway: module.Gateway,
    api: FakeApi,
    spawned: list[dict[str, Any]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    answers = [play(gateway, prompt="SECRET-DU-MESSAGE")]
    for mode in ("401", "500"):
        api.mode = mode
        answers.append(play(gateway, prompt="SECRET-DU-MESSAGE"))
    written = capsys.readouterr()
    shown = json.dumps(answers) + written.err + written.out
    arguments = json.dumps([s["command"] for s in spawned])
    for secret in (TOKEN, "SECRET-DU-MESSAGE", "CONSIGNE-EXACTE"):
        assert secret not in shown
        assert secret not in arguments


def test_nothing_of_a_message_stays_on_the_disk(
    gateway: module.Gateway, spawned: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    private: list[int] = []
    original = module.subprocess.Popen

    def popen(command: list[str], **options: Any) -> Any:
        private.append(stat.S_IMODE(os.stat(options["cwd"]).st_mode))
        return original(command, **options)

    monkeypatch.setattr(module.subprocess, "Popen", popen)
    play(gateway)
    play(gateway)
    homes = [s["home"] for s in spawned]
    assert len(set(homes)) == 2
    assert not any(Path(home).exists() for home in homes)
    assert private == [0o700, 0o700]


@pytest.mark.parametrize("content", [None, "", " \n"])
def test_without_a_token_nothing_is_started(
    binary: str, tmp_path: Path, spawned: list[dict[str, Any]], content: str | None
) -> None:
    file = tmp_path / "absent"
    if content is not None:
        file.write_text(content)
    instance = module.Gateway(binary=binary, token_file=str(file))
    [line] = play(instance)
    assert line == {"type": "error", "kind": "misconfigured", "detail": "aucun jeton"}
    assert spawned == []


# ------------------------------------------------------------------ boucle d'outils


@pytest.mark.parametrize(("mode", "count"), [("tools", 1), ("two", 2)])
def test_a_tool_waits_for_its_result_in_the_same_process(
    gateway: module.Gateway,
    api: FakeApi,
    spawned: list[dict[str, Any]],
    mode: str,
    count: int,
) -> None:
    api.mode = mode
    first = play(gateway)
    tools = [line for line in first if line["type"] == "tool"]
    assert len(tools) == count
    assert tools[0]["name"] == "assistant__list_agenda"
    assert json.loads(tools[0]["input"]) == {"texte": "essai 1"}
    assert first[-1]["stop_reason"] == "tool_use"
    assert alive(spawned) == [True]

    second = play(gateway, results=results(first, "RESULTAT"))

    assert text(second) == "Bonjour a toi. "
    assert len(spawned) == 1
    assert alive(spawned) == [False]
    sent = api.requests[1]["body"]["messages"][-1]["content"]
    blocks = [b for b in sent if b["type"] == "tool_result"]
    assert [b["tool_use_id"] for b in blocks] == [t["id"] for t in tools]
    assert json.dumps(blocks).count("RESULTAT") == count


def test_a_tool_error_is_told_to_the_model(gateway: module.Gateway, api: FakeApi) -> None:
    api.mode = "tools"
    [failed] = results(play(gateway), "refuse")
    play(gateway, results=[{**failed, "is_error": True}])
    [block] = [
        b for b in api.requests[1]["body"]["messages"][-1]["content"] if b["type"] == "tool_result"
    ]
    assert block["is_error"] is True


def test_six_turns_in_one_process(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "loop"
    lines = play(gateway)
    for number in range(2, 7):
        lines = play(gateway, results=results(lines), last=number == 6)
        assert lines[-1]["type"] == "end"
    assert len(api.requests) == 6
    assert len(spawned) == 1
    # Un outil demande au dernier tour : personne ne l'executera, le processus ne reste pas.
    assert alive(spawned) == [False]


def test_a_new_message_replaces_a_process_that_was_waiting(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "tools"
    play(gateway)  # page fermee pendant l'outil : le resultat ne viendra jamais
    api.mode = "ok"
    assert text(play(gateway)) == "Bonjour a toi. "
    assert alive(spawned) == [False, False]


def test_results_for_a_lost_process_start_again_from_the_whole_conversation(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "tools"
    lost = results(play(gateway))
    gateway.close()
    api.mode = "ok"
    assert text(play(gateway, prompt="tout l'historique", results=lost)) == "Bonjour a toi. "
    assert len(spawned) == 2
    assert "tout l'historique" in json.dumps(api.requests[-1]["body"]["messages"])


def test_a_process_nobody_answers_is_stopped(
    gateway: module.Gateway,
    api: FakeApi,
    spawned: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "WAIT_S", 0.3)
    api.mode = "tools"
    play(gateway)
    assert spawned[0]["process"].wait(5) is not None


def test_two_messages_at_once_the_second_is_told_busy(
    gateway: module.Gateway, api: FakeApi
) -> None:
    api.mode = "silent"
    stop = threading.Event()
    first = threading.Thread(target=play, args=(gateway, stop.is_set))
    first.start()
    deadline = time.monotonic() + 10
    while not api.requests and time.monotonic() < deadline:
        time.sleep(0.05)
    assert play(gateway) == [{"type": "error", "kind": "busy", "detail": "occupe"}]
    stop.set()
    first.join(5)
    assert not first.is_alive()


def test_a_client_who_leaves_stops_the_process(
    gateway: module.Gateway, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "silent"
    play(gateway, gone=lambda: bool(api.requests))
    assert alive(spawned) == [False]


# ------------------------------------------------------------------ pannes


@pytest.mark.parametrize(
    ("mode", "kind"),
    [
        ("401", "misconfigured"),
        ("403", "misconfigured"),
        ("429", "rate_limited"),
        ("500", "unavailable"),
        ("529", "unavailable"),
        ("cut", "unavailable"),
        ("cut_tool", "unavailable"),
    ],
)
def test_every_failure_is_told_quickly_and_asked_once(
    gateway: module.Gateway,
    api: FakeApi,
    spawned: list[dict[str, Any]],
    mode: str,
    kind: str,
) -> None:
    api.mode = mode
    started = time.monotonic()
    lines = play(gateway)
    assert (lines[-1]["type"], lines[-1]["kind"]) == ("error", kind)
    assert time.monotonic() - started < 5
    # Jamais rejouee : ni texte ni outil en double. Un jeton refuse l'est une fois, a vide.
    assert len(api.requests) == (2 if kind == "misconfigured" else 1)
    assert not any(line["type"] == "tool" for line in lines)
    assert alive(spawned) == [False]
    if mode == "429":
        [limit] = [line for line in lines if line["type"] == "limit"]
        assert limit["status"] == "rejected"
        assert limit["resets_at"] > time.time()


def test_silence_is_a_failure(
    gateway: module.Gateway, api: FakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "SILENCE_S", 1.0)
    api.mode = "silent"
    assert play(gateway)[-1] == {"type": "error", "kind": "unavailable", "detail": "silence"}


def test_paid_extra_usage_closes_the_door() -> None:
    sent: list[dict[str, Any]] = []
    info = {
        "status": "allowed",
        "resetsAt": 1798809600,
        "isUsingOverage": True,
        "unifiedWindows": {"five_hour": {"utilization": 1.0, "resetsAt": 1798809600}},
    }
    with pytest.raises(module.TurnError) as raised:
        module.Process._limit(info, sent.append)
    assert raised.value.kind == "rate_limited"
    assert sent[0]["windows"] == {"five_hour": {"used": 1.0, "resets_at": 1798809600}}


@pytest.mark.parametrize("mode", ["max_tokens", "refusal", "empty"])
def test_an_answer_that_ends_early_keeps_its_reason(
    gateway: module.Gateway, api: FakeApi, mode: str
) -> None:
    api.mode = mode
    last = play(gateway)[-1]
    assert last["type"] == "end"
    assert last["stop_reason"] == ("end_turn" if mode == "empty" else mode)


# ------------------------------------------------------------------ etat, pour les alertes


def test_a_refused_token_is_known_until_another_is_entered(
    gateway: module.Gateway, api: FakeApi, tmp_path: Path
) -> None:
    token = tmp_path / "token"
    os.utime(token, (1000, 1000))
    assert gateway.health() == {"token_since": 1000, "token_refused": False, "failures": 0}
    api.mode = "401"
    play(gateway)
    assert gateway.health() == {"token_since": 1000, "token_refused": True, "failures": 0}
    os.utime(token, (2000, 2000))
    assert gateway.health()["token_refused"] is False
    token.unlink()
    assert gateway.health() == {"token_since": None, "token_refused": False, "failures": 0}


def test_an_accepted_token_is_no_longer_refused(gateway: module.Gateway, api: FakeApi) -> None:
    api.mode = "401"
    play(gateway)
    api.mode = "ok"
    play(gateway)
    assert gateway.health()["token_refused"] is False


def test_failures_are_counted_until_an_answer_or_an_hour(
    binary: str, tmp_path: Path, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    now = [0.0]
    (tmp_path / "token").write_text(TOKEN)
    gateway = module.Gateway(
        binary=binary, token_file=str(tmp_path / "token"), clock=lambda: now[0]
    )

    def after(mode: str) -> int:
        api.mode = mode
        play(gateway)
        return gateway.health()["failures"]

    assert [after("500"), after("529")] == [1, 2]
    assert after("429") == 0  # une limite atteinte est normale
    assert after("500") == 1
    play(gateway, gone=lambda: True)  # une page fermee ne dit rien
    assert gateway.health()["failures"] == 1
    assert after("ok") == 0
    assert after("500") == 1
    now[0] = module.FORGET_S - 1
    assert gateway.health()["failures"] == 1
    now[0] = module.FORGET_S
    assert gateway.health()["failures"] == 0
    gateway.close()


# ------------------------------------------------------------------ verification d'un jeton


@pytest.mark.parametrize(
    ("mode", "word"),
    [
        ("ok", "ok"),
        ("401", "misconfigured"),
        ("429", "rate_limited"),
        ("402", "unpaid"),
        ("overage", "unpaid"),
        ("500", "unavailable"),
    ],
)
def test_the_check_says_one_word(
    gateway: module.Gateway, api: FakeApi, mode: str, word: str
) -> None:
    api.mode = mode
    assert check.check(gateway) == word
    [tool] = api.requests[0]["body"]["tools"]
    assert tool["name"].endswith(check.TOOL["name"])


def test_the_check_asks_the_model_of_the_chat() -> None:
    routing = Path(__file__).parents[2] / "backend/lorakus/ai/config/routing.toml"
    chain = tomllib.loads(routing.read_text())["tasks"]["chat"]["chain"]
    assert chain[0] == f"claude_code:{check.MODEL}"
