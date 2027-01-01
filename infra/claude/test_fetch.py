"""fetch-claude.sh refuse tout ce qui n'est pas exactement ce que le depot a epingle.

Une vraie signature d'Anthropic (quelques kilo-octets, gardes dans testdata) et de faux programmes.
"""

# ruff: noqa: S101, S603

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

HERE = Path(__file__).parent
RELEASE = Path("claude-code-releases/2.1.352")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    (root / "keys").mkdir(parents=True)
    (root / RELEASE / "linux-x64").mkdir(parents=True)
    shutil.copy(HERE / "testdata/claude-code.asc", root / "keys")
    for name in ("manifest.json", "manifest.json.sig"):
        shutil.copy(HERE / "testdata" / name, root / RELEASE)
    (root / RELEASE / "linux-x64/claude").write_text("#!/bin/sh\necho pirate\n")
    return root


def fetch(source: Path, dest: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(HERE / "fetch-claude.sh"), str(dest), "amd64"],
        env={"PATH": "/usr/bin:/bin", "CLAUDE_RELEASES_URL": f"file://{source}"},
        capture_output=True,
        text=True,
        check=False,
    )


def other_program(source: Path) -> None:
    """Rien a changer : le programme de la fixture est deja un faux."""


def other_manifest(source: Path) -> None:
    path = source / RELEASE / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["platforms"]["linux-x64"]["checksum"] = "0" * 64
    path.write_text(json.dumps(manifest))


def other_key(source: Path) -> None:
    """Un pirate signe son manifeste avec sa propre cle, et publie cette cle."""
    other_manifest(source)
    home = source / "gnupg"
    home.mkdir(mode=0o700)
    gpg = ["gpg", "--homedir", str(home), "--batch", "--quiet"]
    create = ["--passphrase", "", "--quick-generate-key", "pirate", "ed25519", "sign"]
    subprocess.run([*gpg, *create], check=True, capture_output=True)
    manifest = source / RELEASE / "manifest.json"
    signature = source / RELEASE / "manifest.json.sig"
    signature.unlink()
    subprocess.run(
        [*gpg, "--detach-sign", "--output", str(signature), str(manifest)],
        check=True,
        capture_output=True,
    )
    public = subprocess.run([*gpg, "--armor", "--export"], check=True, capture_output=True).stdout
    (source / "keys/claude-code.asc").write_bytes(public)
    subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "all"], check=False)  # noqa: S607


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (other_program, "somme du programme incorrecte"),
        (other_manifest, "signature du manifeste refusee"),
        (other_key, "manifeste signe par une autre cle"),
    ],
)
def test_a_tampered_download_is_refused(
    source: Path, tmp_path: Path, change: Callable[[Path], None], reason: str
) -> None:
    change(source)
    dest = tmp_path / "dest"
    result = fetch(source, dest)
    assert result.returncode == 1
    assert reason in result.stderr
    assert list(dest.iterdir()) == []


def test_a_signed_manifest_of_another_version_is_refused(source: Path, tmp_path: Path) -> None:
    """Un vieux manifeste est bien signe : la version et la somme du depot le refusent."""
    script = (HERE / "fetch-claude.sh").read_text()
    changed = script.replace('VERSION="2.1.352"', 'VERSION="2.1.353"')
    assert changed != script
    (source / RELEASE).rename(source / "claude-code-releases/2.1.353")
    copy = tmp_path / "fetch-claude.sh"
    copy.write_text(changed)
    copy.chmod(0o755)
    result = subprocess.run(
        [str(copy), str(tmp_path / "dest"), "amd64"],
        env={"PATH": "/usr/bin:/bin", "CLAUDE_RELEASES_URL": f"file://{source}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "manifeste d'une autre version" in result.stderr
