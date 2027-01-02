"""Migration academic_0002 (D-AI) : cours en double reunis, devoir sans cours, montee et descente.

La migration est rejouee pour de vrai (alembic, role lorakus_migrator) sur des donnees ecrites
comme l'ancien code les ecrivait : trois ecritures du meme code de cours, donc trois cours.
"""

import asyncio
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from conftest import migrator_sql, wipe_identity
from sqlalchemy.exc import IntegrityError

from lorakus.core.data.export import DataExportContext
from lorakus.db.database import Database
from lorakus.settings import get_settings
from lorakus_modules.academic.export import export_academic
from lorakus_modules.academic.service import course_key

pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[2]
BEFORE = "academic@academic_0001"


def _alembic(*args: str) -> None:
    subprocess.run(  # noqa: S603 (arguments fixes, aucune entree externe)
        [sys.executable, "-m", "alembic", *args], cwd=BACKEND, check=True, capture_output=True
    )


def _sql(statement: str, **params: object) -> list[tuple[Any, ...]]:
    return asyncio.run(migrator_sql(statement, params))


def _user(email: str) -> uuid.UUID:
    user = uuid.uuid4()
    _sql(
        "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
        "VALUES (:id, :email, 'x', 'user')",
        id=user,
        email=email,
    )
    return user


def _course(user: uuid.UUID, name: str, day: int, key: str | None = None) -> uuid.UUID:
    """Un cours tel que l'ancien code l'enregistrait : `day` donne son anciennete."""
    course = uuid.uuid4()
    _sql(
        "INSERT INTO lorakus.acad_courses (id, user_id, name, name_key, created_at) "
        "VALUES (:id, :user, :name, :key, make_timestamptz(2026, 11, :day, 9, 0, 0))",
        id=course,
        user=user,
        name=name,
        key=key or name.lower(),
        day=day,
    )
    return course


def _homework(
    user: uuid.UUID, course: uuid.UUID | None, task: str, title: str = "TP 2", *, done: bool = False
) -> uuid.UUID:
    """Un devoir et sa tache, de titre `task`."""
    ident = uuid.uuid4()
    status = "done" if done else "open"
    _sql(
        "INSERT INTO lorakus.acad_assessments (id, user_id, course_id, kind, title, due_on, "
        "weight, status, completed_at, source_kind) VALUES (:id, :user, :course, 'assignment', "
        ":title, '2026-11-20', 2, :status, CASE WHEN :done THEN now() END, 'user')",
        id=ident,
        user=user,
        course=course,
        title=title,
        status=status,
        done=done,
    )
    _sql(
        "INSERT INTO lorakus.core_tasks (id, user_id, title, due_on, status, completed_at, "
        "owner_module, owner_ref, source_kind, source_ref) VALUES (gen_random_uuid(), :user, "
        ":title, '2026-11-20', :status, CASE WHEN :done THEN now() END, 'academic', :ref, "
        "'module', 'academic')",
        user=user,
        title=task,
        status=status,
        done=done,
        ref=str(ident),
    )
    return ident


def _courses(user: uuid.UUID) -> dict[str, tuple[uuid.UUID, str]]:
    rows = _sql("SELECT name, id, name_key FROM lorakus.acad_courses WHERE user_id = :u", u=user)
    return {name: (ident, key) for name, ident, key in rows}


def _homeworks(user: uuid.UUID) -> dict[uuid.UUID, tuple[Any, ...]]:
    """Chaque devoir : son cours, son titre, son statut, et le titre de sa tache."""
    rows = _sql(
        "SELECT a.id, a.course_id, a.title, a.status, t.title FROM lorakus.acad_assessments a "
        "JOIN lorakus.core_tasks t ON t.owner_ref = a.id::text AND t.user_id = a.user_id "
        "WHERE a.user_id = :u",
        u=user,
    )
    return {row[0]: row[1:] for row in rows}


def _guards() -> list[tuple[Any, ...]]:
    """RLS, politiques et contraintes des deux tables, telles que PostgreSQL les connait."""
    return _sql(
        "SELECT relname, relrowsecurity::text || relforcerowsecurity::text, '' FROM pg_class "
        "WHERE relname IN ('acad_courses', 'acad_assessments') UNION ALL "
        "SELECT tablename || '.' || policyname, roles::text || cmd, qual || with_check "
        "FROM pg_policies WHERE tablename LIKE 'acad_%' UNION ALL "
        "SELECT conrelid::regclass || '.' || conname, contype::text, pg_get_constraintdef(oid) "
        "FROM pg_constraint WHERE conrelid::regclass::text LIKE '%acad_%' AND contype <> 'n' "
        "ORDER BY 1"
    )


def test_twin_courses_are_joined_and_no_homework_is_lost() -> None:
    asyncio.run(wipe_identity())
    guards = _guards()
    _alembic("downgrade", BEFORE)
    try:
        # Seule la regle de la colonne ajoutee ensuite (academic_0004) part avec elle.
        later = "acad_assessments.ck_acad_assessments_sessions"
        assert _guards() == [guard for guard in guards if guard[0] != later]
        anas, other = _user("a@example.com"), _user("b@example.com")
        dashed = _course(anas, "CSEC-504", 3)
        kept = _course(anas, "CSEC 504", 1)
        glued = _course(anas, "csec504", 2)
        maths, maths11 = _course(anas, "Maths 1", 1), _course(anas, "Maths 11", 1)
        nets, nets2 = _course(anas, "Réseaux", 1, "reseaux"), _course(anas, "Réseaux avancés", 1)
        same = _homework(anas, kept, "CSEC 504 : TP 2")
        twin = _homework(anas, glued, "csec504 : TP 2")  # le meme devoir, note deux fois
        finished = _homework(anas, glued, "csec504 : TP 1", "TP 1", done=True)
        alone = _homework(anas, dashed, "CSEC-504 : Projet", "Projet")
        apart = _homework(anas, maths11, "Maths 11 : DM", "DM")
        # Chez un autre, le meme code reste a lui ; son ancienne cle est deja la nouvelle.
        theirs = _course(other, "csec504", 1)
        his = _homework(other, theirs, "csec504 : TP 2")
    finally:
        _alembic("upgrade", "heads")

    assert _guards() == guards
    assert _courses(anas) == {
        "CSEC 504": (kept, "csec504"),  # le plus ancien garde son nom
        "Maths 1": (maths, "maths1"),
        "Maths 11": (maths11, "maths11"),
        "Réseaux": (nets, "reseaux"),
        "Réseaux avancés": (nets2, "reseaux avances"),
    }
    assert _homeworks(anas) == {
        same: (kept, "TP 2", "open", "CSEC 504 : TP 2"),
        twin: (kept, "TP 2", "open", "CSEC 504 : TP 2"),  # garde, meme identique
        finished: (kept, "TP 1", "done", "CSEC 504 : TP 1"),
        alone: (kept, "Projet", "open", "CSEC 504 : Projet"),
        apart: (maths11, "DM", "open", "Maths 11 : DM"),
    }
    assert _courses(other) == {"csec504": (theirs, "csec504")}
    assert _homeworks(other) == {his: (theirs, "TP 2", "open", "csec504 : TP 2")}
    # La copie de la regle dans la migration est bien celle du service.
    for name, (_, key) in {**_courses(anas), **_courses(other)}.items():
        assert key == course_key(name)

    audited = _sql(
        "SELECT user_id, details FROM lorakus.core_audit_events "
        "WHERE action = 'academic.course_merge' ORDER BY id"
    )
    assert audited == [
        (anas, {"course_id": str(kept), "merged": str(glued), "assessments": 2}),
        (anas, {"course_id": str(kept), "merged": str(dashed), "assessments": 1}),
    ]


def test_going_back_keeps_every_homework_and_coming_again_works() -> None:
    asyncio.run(wipe_identity())
    anas, other, third = _user("a@example.com"), _user("b@example.com"), _user("c@example.com")
    code = _course(anas, "CSEC 504", 1, "csec504")
    spaced = _course(anas, "Maths 1", 1, "maths1")
    with_course = _homework(anas, code, "CSEC 504 : TP 2")
    without = _homework(anas, None, "DM", "DM")
    finished = _homework(anas, None, "TP 9", "TP 9", done=True)
    mine = _course(other, "SANS COURS", 1, "sans cours")  # il en avait deja un de ce nom
    his = _homework(other, None, "DM", "DM")
    _course(third, "Algo 2", 1, "algo2")  # rien sans cours : aucun cours n'est ajoute
    try:
        _alembic("downgrade", BEFORE)
        courses = _courses(anas)
        assert set(courses) == {"CSEC 504", "Maths 1", "Sans cours"}
        assert (courses["CSEC 504"], courses["Maths 1"]) == (
            (code, "csec 504"),  # l'ancien code retrouve ses cours
            (spaced, "maths 1"),
        )
        nowhere, key = courses["Sans cours"]
        assert key == "sans cours"
        assert _homeworks(anas) == {
            with_course: (code, "TP 2", "open", "CSEC 504 : TP 2"),
            without: (nowhere, "DM", "open", "Sans cours : DM"),
            finished: (nowhere, "TP 9", "done", "Sans cours : TP 9"),
        }
        assert _courses(other) == {"SANS COURS": (mine, "sans cours")}
        assert _homeworks(other) == {his: (mine, "DM", "open", "SANS COURS : DM")}
        assert set(_courses(third)) == {"Algo 2"}
        with pytest.raises(IntegrityError, match="course_id"):
            _homework(anas, None, "x", "x")  # de nouveau obligatoire
    finally:
        _alembic("upgrade", "heads")
    assert _courses(anas)["CSEC 504"] == (code, "csec504")
    assert set(_homeworks(anas)) == {with_course, without, finished}
    # Rien n'etait en double : aucune reunion.
    assert _sql("SELECT 1 FROM lorakus.core_audit_events WHERE action LIKE '%merge'") == []


def test_what_the_old_code_wrote_after_a_rollback_can_still_go_back() -> None:
    """`make rollback` remet l'ancien code sur ce schema : il ne reconnait plus « Maths 1 » (cle
    « maths1 ») et peut en creer un second. La descente les reunit au lieu d'echouer."""
    asyncio.run(wipe_identity())
    anas = _user("a@example.com")
    first = _course(anas, "Maths 1", 1, "maths1")
    second = _course(anas, "maths 1", 2, "maths 1")
    one, two = _homework(anas, first, "Maths 1 : DM"), _homework(anas, second, "maths 1 : DM")
    try:
        _alembic("downgrade", BEFORE)
        assert _courses(anas) == {"Maths 1": (first, "maths 1")}
        assert {k: v[0] for k, v in _homeworks(anas).items()} == {one: first, two: first}
    finally:
        _alembic("upgrade", "heads")


def test_my_data_keeps_a_homework_without_a_course() -> None:
    asyncio.run(wipe_identity())
    anas = _user("a@example.com")
    _homework(anas, None, "DM", "DM")

    async def _export() -> dict[str, Any]:
        database = Database.connect(get_settings())
        try:
            context = DataExportContext(anas, lambda: database.transaction(anas))
            return await export_academic(context)
        finally:
            await database.close()

    exported = asyncio.run(_export())
    assert exported["courses"] == []
    assert [(a["title"], a["course_id"]) for a in exported["assessments"]] == [("DM", None)]


def test_a_homework_without_a_date_survives_going_back_and_coming_again() -> None:
    """academic_0003 : la descente lui donne la date du jour, a sa tache aussi ; rien d'autre ne
    bouge, et aucun devoir n'est supprime."""
    asyncio.run(wipe_identity())
    anas = _user("a@example.com")
    dated = _homework(anas, None, "DM 1", "DM 1")
    undated = _homework(anas, None, "DM 2", "DM 2")
    finished = _homework(anas, None, "DM 3", "DM 3", done=True)
    for ident in (undated, finished):
        _sql("UPDATE lorakus.acad_assessments SET due_on = NULL WHERE id = :id", id=ident)
        _sql("UPDATE lorakus.core_tasks SET due_on = NULL WHERE owner_ref = :id", id=str(ident))
    _sql(
        "INSERT INTO lorakus.core_tasks (id, user_id, title, status, source_kind) "
        "VALUES (gen_random_uuid(), :user, 'Une tache sans date', 'open', 'user')",
        user=anas,
    )

    def dates() -> dict[Any, Any]:
        rows = _sql(
            "SELECT t.title, a.due_on, t.due_on FROM lorakus.core_tasks t "
            "LEFT JOIN lorakus.acad_assessments a ON a.id::text = t.owner_ref"
        )
        return {title: (due, task) for title, due, task in rows}

    before = dates()
    assert before["DM 2"] == (None, None)
    [(day,)] = _sql("SELECT CURRENT_DATE")
    try:
        _alembic("downgrade", "academic@academic_0002")
        with pytest.raises(IntegrityError, match="due_on"):
            _sql("UPDATE lorakus.acad_assessments SET due_on = NULL")
        after = dates()
        assert after == {**before, "DM 2": (day, day), "DM 3": (day, day)}
    finally:
        _alembic("upgrade", "heads")
    assert dates() == after and set(_homeworks(anas)) == {dated, undated, finished}
