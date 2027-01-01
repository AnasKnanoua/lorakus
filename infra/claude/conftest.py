"""Le vrai Claude Code, dirige vers le faux serveur Anthropic (aucun compte, aucun reseau)."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import gateway as module
import pytest
from fake_api import FakeApi

TOKEN = "sk-ant-oat01-ne-doit-jamais-apparaitre"  # noqa: S105


@pytest.fixture(scope="session")
def binary() -> str:
    """Sans le programme, ces tests echouent : le verrou se lit sur la requete vraiment envoyee."""
    path = os.environ.get("CLAUDE_TEST_BINARY", "")
    if not path:
        pytest.fail("CLAUDE_TEST_BINARY absent : lancer make claude-check")
    return path


@pytest.fixture
def api() -> Iterator[FakeApi]:
    server = FakeApi()
    yield server
    server.close()


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch, api: FakeApi) -> list[dict[str, Any]]:
    """Chaque lancement de Claude Code, dirige vers le faux serveur et rien d'autre."""
    seen: list[dict[str, Any]] = []
    original = module.subprocess.Popen

    def popen(command: list[str], **options: Any) -> Any:
        seen.append({"command": command, "env": dict(options["env"]), "home": options["cwd"]})
        options["env"] = {**options["env"], "ANTHROPIC_BASE_URL": api.url}
        process = original(command, **options)
        seen[-1]["process"] = process
        return process

    monkeypatch.setattr(module.subprocess, "Popen", popen)
    return seen


@pytest.fixture
def gateway(binary: str, tmp_path: Path, spawned: list[dict[str, Any]]) -> Iterator[module.Gateway]:
    token = tmp_path / "token"
    token.write_text(TOKEN + "\n")
    instance = module.Gateway(binary=binary, token_file=str(token))
    yield instance
    instance.close()
