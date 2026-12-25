"""Jobs : port JobQueue, implementation Procrastinate, contexte utilisateur."""

import asyncio
import time
import uuid
from typing import Any

import pytest
from conftest import migrator_sql
from sqlalchemy import text

from lorakus.core.identity.service import IdentityService
from lorakus.core.jobs import procrastinate_queue as queue_module
from lorakus.core.jobs.port import JobContext, JobRegistry
from lorakus.core.jobs.procrastinate_queue import JobsStoppedError, ProcrastinateQueue
from lorakus.db.database import Database
from lorakus.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def test_registry_rules() -> None:
    registry = JobRegistry()

    async def handler(_ctx: JobContext, _payload: dict[str, Any]) -> None:
        return None

    registry.add("demo.do_it", handler)
    for bad in ("sans_point", "Demo.x"):
        with pytest.raises(ValueError, match="invalide"):
            registry.add(bad, handler)
    with pytest.raises(ValueError, match="deux fois"):
        registry.add("demo.do_it", handler)


async def _run_pending(queue: ProcrastinateQueue) -> None:
    await queue.app.run_worker_async(wait=False, install_signal_handlers=False)


async def test_job_runs_with_its_payload_as_its_user(
    database: Database, identity: IdentityService
) -> None:
    user = await identity.create_owner("a@example.com", "mot de passe assez long")
    seen: list[tuple[str, uuid.UUID | None, object, dict[str, Any], int]] = []

    async def handler(ctx: JobContext, payload: dict[str, Any]) -> None:
        async with ctx.transaction() as session:
            current = await session.scalar(text("SELECT lorakus.current_user_id()"))
        seen.append((ctx.name, ctx.user_id, current, payload, ctx.attempt))

    registry = JobRegistry()
    registry.add("demo.compute", handler)
    queue = ProcrastinateQueue(get_settings(), database, registry)
    await queue.open()
    try:
        assert await queue.enqueue("demo.compute", {"item_id": "7"}, user_id=user)
        await _run_pending(queue)
    finally:
        await queue.close()

    assert seen == [("demo.compute", user, user, {"item_id": "7"}, 1)]


async def test_lock_prevents_duplicates_and_unknown_jobs_are_refused(database: Database) -> None:
    async def handler(_ctx: JobContext, _payload: dict[str, Any]) -> None:
        return None

    registry = JobRegistry()
    registry.add("demo.sync", handler)
    queue = ProcrastinateQueue(get_settings(), database, registry)
    await queue.open()
    try:
        assert await queue.enqueue("demo.sync", lock="sync:1")
        assert not await queue.enqueue("demo.sync", lock="sync:1")
        with pytest.raises(ValueError, match="inconnu"):
            await queue.enqueue("demo.nope")
    finally:
        await queue.close()


async def test_failures_are_counted_and_retried(database: Database) -> None:
    async def broken(_ctx: JobContext, _payload: dict[str, Any]) -> None:
        raise ConnectionError("indisponible")

    registry = JobRegistry()
    registry.add("demo.broken", broken)
    queue = ProcrastinateQueue(get_settings(), database, registry)
    before = queue_module.JOB_FAILURES.labels(job="demo.broken")._value.get()  # type: ignore[attr-defined]
    await queue.open()
    try:
        await queue.enqueue("demo.broken")
        await _run_pending(queue)
    finally:
        await queue.close()
    after = queue_module.JOB_FAILURES.labels(job="demo.broken")._value.get()  # type: ignore[attr-defined]
    assert after == before + 1
    # Echec retente plus tard (attente exponentielle), pas abandonne.
    assert await migrator_sql("SELECT status, attempts FROM lorakus.procrastinate_jobs") == [
        ("todo", 1)
    ]


async def test_a_lost_database_ends_the_worker_and_the_next_one_works(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PostgreSQL redemarre : la connexion d'ecoute tombe et la suivante est refusee."""
    done: list[int] = []
    started = asyncio.Event()
    release = asyncio.Event()
    second = asyncio.Event()

    async def handler(_ctx: JobContext, payload: dict[str, Any]) -> None:
        started.set()
        if payload["n"] == 1:
            await release.wait()
        done.append(payload["n"])
        if payload["n"] == 2:
            second.set()

    registry = JobRegistry()
    registry.add("demo.work", handler)
    # Comme en production : sans aucun job periodique, Procrastinate ne surveille pas l'ecoute.
    registry.add("demo.yearly", handler, cron="0 0 1 1 *")
    queue = ProcrastinateQueue(get_settings(), database, registry)
    connector = queue.app.connector
    listening = asyncio.Event()
    lost = asyncio.Event()

    async def listen_then_fail(*_args: Any, **_kwargs: Any) -> None:
        listening.set()
        await lost.wait()
        raise ConnectionError("PostgreSQL redemarre")

    await queue.open()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(connector, "listen_notify", listen_then_fail)
            await queue.enqueue("demo.work", {"n": 1})
            worker = asyncio.create_task(queue.run_worker(asyncio.Event()))
            async with asyncio.timeout(10):
                await listening.wait()
                await started.wait()
            lost.set()
            # Le job en cours n'est pas interrompu : le worker l'attend avant de se terminer.
            await asyncio.sleep(0.2)
            assert not worker.done()
            release.set()
            with pytest.raises(JobsStoppedError):
                async with asyncio.timeout(10):
                    await worker
        assert done == [1]
        # Le processus relance : le job suivant est execute, le premier ne l'est pas une 2e fois.
        await queue.enqueue("demo.work", {"n": 2})
        stop = asyncio.Event()
        again = asyncio.create_task(queue.run_worker(stop))
        async with asyncio.timeout(10):
            await second.wait()
        assert done == [1, 2]
        # Arret demande : fin normale, sans exception.
        stop.set()
        async with asyncio.timeout(10):
            await again
    finally:
        await queue.close()
    assert await migrator_sql("SELECT status FROM lorakus.procrastinate_jobs ORDER BY id") == [
        ("succeeded",),
        ("succeeded",),
    ]


async def test_the_last_job_end_is_measured(database: Database) -> None:
    async def broken(_ctx: JobContext, _payload: dict[str, Any]) -> None:
        raise ConnectionError("indisponible")

    registry = JobRegistry()
    registry.add("demo.broken", broken)
    queue = ProcrastinateQueue(get_settings(), database, registry)
    queue._last_job_end = time.monotonic() - 1000
    assert queue.seconds_since_last_job() >= 1000
    await queue.open()
    try:
        await queue.enqueue("demo.broken")
        await _run_pending(queue)
    finally:
        await queue.close()
    # Un job en echec prouve aussi que le worker tourne.
    assert queue.seconds_since_last_job() < 60
