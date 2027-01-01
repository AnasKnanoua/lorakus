"""infra/deploy/my-claude.sh et sa place dans deploy.sh, avec un faux Docker (aucun compte)."""

# ruff: noqa: S101, S603

import os
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

REPO = Path(__file__).parents[2]
IMAGE = "ghcr.io/exemple/lorakus-claude@sha256:" + "a" * 64
OLD, NEW = ("sk-ant-oat01-" + letter * 80 for letter in "on")

# Note chaque commande (jamais l'entree standard), et repond selon le dossier `answers`.
DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE/calls"
answer() { cat "$FAKE/answers/$1" 2>/dev/null || echo "$2"; }
case "$*" in
  "version "*) answer version 29.1.3 ;;
  "ps "*) echo running ;;
  "network inspect lorakus-claude") [ ! -e "$FAKE/answers/no-network" ] ;;
  *"run --rm claude-login"*) echo "voici le jeton" ;;
  *"/app/check.py"*)
    ls -l "$LORAKUS_CLAUDE_DIR/candidate/token" >> "$FAKE/candidate"
    answer check ok ;;
  *" up "*"claude claude-proxy") [ ! -e "$FAKE/answers/gateway-down" ] ;;
  *) ;;
esac
"""
# Le deploy.sh que my-claude.sh appelle : l'API redemarre, la base donne le choix.
DEPLOY = """#!/usr/bin/env bash
token=sans; [ -s "$LORAKUS_ROOT/claude/token/token" ] && token=avec
echo "deploy.sh $* ($token jeton)" >> "$FAKE/calls"
case "$*" in *psql*) cat "$FAKE/answers/choice" 2>/dev/null || echo api_key ;; esac
"""
FETCH = """#!/usr/bin/env bash
echo "fetch $1" >> "$FAKE/calls"
[ ! -e "$FAKE/answers/no-download" ] || exit 1
echo programme > "$1/claude"
"""


@dataclass
class Server:
    root: Path
    fake: Path
    env: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def token(self) -> Path:
        return self.root / "claude/token/token"

    def answer(self, name: str, text: str = "") -> None:
        (self.fake / "answers" / name).write_text(text)

    def calls(self) -> str:
        path = self.fake / "calls"
        return path.read_text() if path.exists() else ""

    def run(self, command: str, typed: str = "") -> tuple[int, str]:
        done = subprocess.run(
            [str(REPO / "infra/deploy/my-claude.sh"), command],
            env=self.env,
            input=typed,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return done.returncode, done.stdout + done.stderr

    def install(self, token: str = OLD) -> None:
        self.token.parent.mkdir(parents=True, exist_ok=True)
        self.token.write_text(token + "\n")


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def server(tmp_path: Path) -> Server:
    root, fake = tmp_path / "lorakus", tmp_path / "fake"
    (fake / "answers").mkdir(parents=True)
    _script(fake / "bin/docker", DOCKER)
    _script(root / "app/infra/deploy/deploy.sh", DEPLOY)
    _script(root / "app/infra/claude/fetch-claude.sh", FETCH)
    (root / "release.env").write_text(f"LORAKUS_RELEASE_COMMIT=x\nLORAKUS_CLAUDE_IMAGE={IMAGE}\n")
    # Le disque de ce poste ne doit pas decider du resultat.
    _script(fake / "bin/df", "#!/bin/sh\ncat $FAKE/answers/disk 2>/dev/null || echo ' 9000'\n")
    env = {
        "PATH": f"{fake / 'bin'}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "FAKE": str(fake),
        "LORAKUS_ROOT": str(root),
    }
    return Server(root, fake, env)


# ------------------------------------------------------------------ installer


def test_connect_installs_checks_then_attaches_the_api(server: Server) -> None:
    code, said = server.run("connect", f"{NEW}\n\n")
    assert code == 0, said
    assert "CONNECTE" in said and "measure" in said
    assert server.token.read_text() == NEW + "\n"
    calls = server.calls()
    order = [
        "fetch",
        "run --rm claude-login",
        "/app/check.py",
        "up -d --wait",
        "--no-deps api (avec",
    ]
    places = [calls.index(step) for step in order]
    assert places == sorted(places)


def test_the_token_is_never_shown_nor_given_as_an_argument(server: Server) -> None:
    _, said = server.run("connect", f"{NEW}\n\n")
    assert NEW not in said
    assert NEW not in server.calls()
    everywhere = [p for p in server.root.rglob("*") if p.is_file() and NEW in p.read_text()]
    assert everywhere == [server.token]


def test_only_deploy_and_the_container_can_read_the_token(server: Server) -> None:
    server.run("connect", f"{NEW}\n\n")
    assert stat.S_IMODE((server.root / "claude").stat().st_mode) == 0o700
    assert stat.S_IMODE(server.token.parent.stat().st_mode) == 0o755
    assert stat.S_IMODE(server.token.stat().st_mode) == 0o644
    assert (server.fake / "candidate").read_text().startswith("-rw-r--r--")


@pytest.mark.parametrize(
    "typed",
    [
        f"{NEW[:40]}\n{NEW[40:]}\n\n",  # coupe par le terminal
        f"\n\n{NEW}\n\n",  # une entree de trop a l'etape d'avant
        f"  {NEW} \n\n",
        f"\x1b[200~{NEW}\x1b[201~\n\n",
        f"autre chose\n\n{NEW}\n\n",  # recolle apres le message
    ],
)
def test_a_clumsy_paste_still_works(server: Server, typed: str) -> None:
    code, said = server.run("connect", typed)
    assert code == 0, said
    assert server.token.read_text() == NEW + "\n"


@pytest.mark.parametrize("typed", ["", "\n\n\n", "sk-ant-api03-" + "x" * 90 + "\n\n"])
def test_nothing_usable_changes_nothing(server: Server, typed: str) -> None:
    code, said = server.run("connect", typed)
    assert code == 1 and "rien n'a change" in said
    assert not server.token.exists()
    assert "check.py" not in server.calls()


@pytest.mark.parametrize(
    ("answer", "word"), [("misconfigured", "refuse ce jeton"), ("unavailable", "pas repondu")]
)
def test_a_token_that_is_not_accepted_leaves_the_old_one(
    server: Server, answer: str, word: str
) -> None:
    server.install(OLD)
    server.answer("check", answer)
    code, said = server.run("connect", f"{NEW}\n\n")
    assert code == 1 and word in said
    assert server.token.read_text() == OLD + "\n"
    assert not (server.root / "claude/candidate").exists()
    assert "--no-deps api" not in server.calls()


def test_a_reached_limit_proves_the_token(server: Server) -> None:
    server.answer("check", "rate_limited")
    code, said = server.run("connect", f"{NEW}\n\n")
    assert code == 0 and "limite" in said
    assert server.token.exists()


def test_a_gateway_that_does_not_start_puts_everything_back(server: Server) -> None:
    server.answer("gateway-down")
    code, _ = server.run("connect", f"{NEW}\n\n")
    assert code == 1
    assert not server.token.exists()
    assert server.calls().rstrip().splitlines()[-2].endswith("--no-deps api (sans jeton)")

    server.install(OLD)
    code, _ = server.run("connect", f"{NEW}\n\n")
    assert code == 1
    assert server.token.read_text() == OLD + "\n"
    assert list((server.root / "claude").glob("previous*")) == []


@pytest.mark.parametrize("version", ["27.5.1", "20.10.24", "", "inconnue"])
def test_an_old_docker_is_refused_before_anything(server: Server, version: str) -> None:
    server.answer("version", version)
    code, said = server.run("connect", f"{NEW}\n\n")
    assert code == 1 and "28" in said and "Rien n'a ete installe" in said
    assert not (server.root / "claude").exists()
    assert "fetch" not in server.calls()


@pytest.mark.parametrize("version", ["28.0.0", "28.5.2+1", "30.1.0"])
def test_a_recent_docker_is_accepted(server: Server, version: str) -> None:
    server.answer("version", version)
    assert server.run("connect", f"{NEW}\n\n")[0] == 0


def test_a_full_disk_is_refused(server: Server) -> None:
    server.answer("disk", " 900\n")
    code, said = server.run("connect", f"{NEW}\n\n")
    assert code == 1 and "900 Mo" in said
    assert "fetch" not in server.calls()


@pytest.mark.parametrize("choice", ["my_claude", ""])
def test_the_key_must_answer_before_the_first_install(server: Server, choice: str) -> None:
    """Sinon ses vrais messages partiraient vers Claude avant la mesure."""
    server.answer("choice", choice)
    assert server.run("connect", f"{NEW}\n\n")[0] == 1
    assert not server.token.exists()
    assert "claude-login" not in server.calls()


def test_replacing_does_not_ask_to_go_back_to_the_key(server: Server) -> None:
    server.install(OLD)
    server.answer("choice", "my_claude")
    assert server.run("connect", f"{NEW}\n\n")[0] == 0
    assert server.token.read_text() == NEW + "\n"


# ------------------------------------------------------------------ mesurer, retirer, mettre a jour


def test_measuring_needs_the_key_to_answer(server: Server) -> None:
    server.install()
    server.answer("choice", "my_claude")
    code, said = server.run("measure")
    assert code == 1 and "Cle API" in said
    assert "claude-bench" not in server.calls()


def test_measuring_keeps_the_report(server: Server) -> None:
    server.install()
    code, said = server.run("measure")
    assert code == 0, said
    assert "claude-bench" in server.calls()
    assert OLD not in said
    assert "Memoire de la passerelle" in (server.root / "claude/measure.txt").read_text()


def test_removing_leaves_nothing_and_detaches_the_api_first(server: Server) -> None:
    server.install()
    code, said = server.run("remove")
    assert code == 0, said
    assert not (server.root / "claude").exists()
    calls = server.calls()
    assert calls.index("--no-deps api (sans jeton)") < calls.index(" down ")


def test_removing_works_without_an_image_in_the_release(server: Server) -> None:
    server.install()
    (server.root / "release.env").write_text("LORAKUS_RELEASE_COMMIT=x\n")
    assert server.run("remove")[0] == 0
    assert not server.token.exists()


def test_refresh_without_a_token_does_nothing(server: Server) -> None:
    code, _ = server.run("refresh")
    assert code == 0
    assert server.calls() == ""
    assert not (server.root / "claude").exists()


def test_refresh_keeps_the_running_gateway_when_the_download_fails(server: Server) -> None:
    server.install()
    server.answer("no-download")
    code, _ = server.run("refresh")
    assert code == 1
    assert " up " not in server.calls()


def test_status_never_shows_the_token(server: Server) -> None:
    server.install()
    code, said = server.run("status")
    assert code == 0 and "expire vers le" in said
    assert OLD not in said


# ------------------------------------------------------------------ deploy.sh


def _compose(server: Server) -> str:
    """La commande docker compose que le vrai deploy.sh lancerait."""
    before = len(server.calls())
    subprocess.run(
        [str(REPO / "infra/deploy/deploy.sh"), "compose", "ps"], env=server.env, check=True
    )
    return server.calls()[before:]


def test_the_api_joins_the_gateway_only_when_everything_is_there(server: Server) -> None:
    overlay = server.root / "app/compose.claude-api.yml"
    overlay.write_text("")
    assert "compose.claude-api.yml" not in _compose(server)  # pas de jeton
    server.install()
    assert f"-f {overlay}" in _compose(server)
    server.answer("no-network")
    assert "compose.claude-api.yml" not in _compose(server)
    (server.fake / "answers/no-network").unlink()
    overlay.unlink()  # version anterieure
    assert "compose.claude-api.yml" not in _compose(server)
    overlay.write_text("")
    server.token.write_text("")
    assert "compose.claude-api.yml" not in _compose(server)
