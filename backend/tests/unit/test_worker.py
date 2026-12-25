"""Test de sante du worker : un battement de coeur trop ancien le declare malade."""

import asyncio
import os
import time
from pathlib import Path
from typing import Any

import pytest

from lorakus import worker
from lorakus.core.jobs.port import registry
from lorakus.core.jobs.procrastinate_queue import JobsStoppedError


def test_healthcheck_reads_the_heartbeat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    beat = tmp_path / "beat"
    monkeypatch.setattr(worker, "HEARTBEAT_FILE", beat)
    assert worker.main(["healthcheck"]) == 1
    beat.touch()
    assert worker.main(["healthcheck"]) == 0
    old = time.time() - worker.HEARTBEAT_MAX_AGE_S - 5
    os.utime(beat, (old, old))
    assert worker.main(["healthcheck"]) == 1


class _Queue:
    def __init__(self, silence: float) -> None:
        self.silence = silence

    def seconds_since_last_job(self) -> float:
        return self.silence


@pytest.mark.anyio
@pytest.mark.parametrize(("silence", "beats"), [(0, True), (300, True), (301, False)])
async def test_the_heartbeat_stops_when_no_job_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, silence: float, beats: bool
) -> None:
    beat = tmp_path / "beat"
    monkeypatch.setattr(worker, "HEARTBEAT_FILE", beat)
    stop = asyncio.Event()
    task = asyncio.create_task(worker._heartbeat(stop, _Queue(silence)))  # type: ignore[arg-type]
    await asyncio.sleep(0.01)
    stop.set()
    await task
    assert beat.exists() is beats


def test_the_core_runs_a_job_every_minute() -> None:
    """Sans un job frequent, un worker sain paraitrait malade (JOBS_MAX_SILENCE_S)."""
    assert registry.schedules["signals.dispatch"] == "* * * * *"


def test_the_process_fails_when_the_jobs_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Docker relance le worker : il doit donc se terminer, en erreur, en fermant la file."""
    closed: list[bool] = []

    class StoppedQueue(_Queue):
        def __init__(self, *_args: Any) -> None:
            super().__init__(0)

        async def open(self) -> None: ...

        async def close(self) -> None:
            closed.append(True)

        async def run_worker(self, _stop: asyncio.Event) -> None:
            raise JobsStoppedError

    class IdleRelay:
        def __init__(self, *_args: Any) -> None: ...

        async def run_forever(self, stop: asyncio.Event) -> None:
            await stop.wait()

    monkeypatch.setattr(worker, "HEARTBEAT_FILE", tmp_path / "beat")
    monkeypatch.setattr(worker, "ProcrastinateQueue", StoppedQueue)
    monkeypatch.setattr(worker, "OutboxRelay", IdleRelay)
    monkeypatch.setattr(worker, "configure_logging", lambda **_kwargs: None)
    monkeypatch.setattr(worker, "configure_telemetry", lambda **_kwargs: None)
    monkeypatch.setattr(worker, "start_metrics_server", lambda _port: None)
    with pytest.raises(JobsStoppedError):
        worker.main([])
    assert closed == [True]
