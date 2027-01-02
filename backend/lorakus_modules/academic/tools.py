"""Outil du chat du module academic (PR 46, ADR 0040) : proposer un devoir ou un examen.

L'outil est `write` : il ne fait rien de lui-meme. Le ToolRuntime affiche une carte dont le
TEXTE est ecrit ici, a partir des arguments valides et des donnees de l'utilisateur, jamais
par le modele. La carte donne l'echeance en date ABSOLUE, calculee dans le fuseau du compte :
si le modele a mal compris « vendredi », l'utilisateur le voit avant de confirmer. Elle dit
aussi quand le cours n'existe pas encore (« nouveau cours »), ou qu'il n'y en a pas (« Sans
cours », D-AI) : une faute ou un oubli du modele se voit avant le clic.

Sans date, le devoir se note quand meme, « a preciser » (D-AP) : le modele demande la date apres
avoir montre la carte, jamais avant. « Deux devoirs de maths » est un nombre, pas deux demandes
identiques : le code ecrit « Devoir 1 » et « Devoir 2 ». La date dite ensuite complete le devoir qui
l'attend, et la carte montre lequel. S'il y en a plus que dit, l'outil les nomme et le modele
demande lequel : rien n'est choisi au hasard.

Refuses avant toute carte : une date passee ou trop lointaine, une evaluation ouverte
identique (meme cours ou sans cours, meme titre, meme echeance), un cours de trop.
"""

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import func, select

from lorakus.core.account.clock import local_today
from lorakus.core.account.dates import duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.service import MAX_ESTIMATE_MINUTES
from lorakus.core.planning.spread import first_day, slots
from lorakus.core.tools.inert import inert
from lorakus.core.tools.said import gives_date, names_it
from lorakus.core.tools.spec import (
    Lasting,
    Revision,
    ToldToolError,
    ToolCall,
    ToolError,
    ToolSpec,
    WaitingCard,
)
from lorakus_modules.academic.models import Course
from lorakus_modules.academic.service import (
    MAX_COURSE_CHARS,
    MAX_COURSES,
    MAX_TITLE_CHARS,
    AcademicError,
    AssessmentNotFoundError,
    AssessmentView,
    CourseNotFoundError,
    CourseView,
    InCourse,
    NewAssessment,
    add_assessment,
    add_course,
    check_due,
    clean_course_name,
    clean_title,
    clean_weight,
    find_course,
    find_open_duplicate,
    give_date,
    is_cut,
    known_minutes,
    numbered_titles,
    same_name,
    task_title,
    undated,
)
from lorakus_modules.academic.sessions import minutes_of, revision_line

KindFr = Literal["devoir", "examen"]
KIND: Final[dict[str, Literal["assignment", "exam"]]] = {"devoir": "assignment", "examen": "exam"}
DEFAULT_TITLE: Final[dict[str, str]] = {"devoir": "Devoir", "examen": "Examen"}
MAX_TOGETHER: Final = 10  # « deux devoirs de maths » ; au-dela, presque toujours une erreur
NAMED: Final = 3
NO_DATE: Final = "à préciser"


class AddAssessmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_COURSE_CHARS,
        description="Nom du cours, tel que l'utilisateur le dit (ex. « Machine Learning »). "
        "Absent s'il n'en dit aucun : le devoir se note sans cours ; ne le demande pas et n'en "
        "invente pas.",
    )
    kind: KindFr = Field(
        default="devoir", description="« devoir » (travail à rendre) ou « examen »."
    )
    due_on: date | None = Field(
        default=None,
        description="Échéance du devoir ou jour de l'examen, date exacte AAAA-MM-JJ calculée "
        "depuis la date du jour donnée plus haut. Absente s'il ne la dit pas : n'en invente "
        "jamais, propose quand même la carte (« à préciser ») et demande la date ensuite, en "
        "une phrase courte.",
    )
    count: int = Field(
        default=1,
        ge=1,
        le=MAX_TOGETHER,
        description="Nombre, quand il en annonce plusieurs du même cours sans les distinguer "
        "(« deux devoirs de maths » : 2, un seul appel) ; sinon 1.",
    )
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_TITLE_CHARS,
        description="Intitulé court, sans le nom du cours (ex. « TP 2 », « Quiz », « Partiel ») ; "
        "absent si l'utilisateur n'en donne pas. S'il en a déjà un du même nom et que c'en est un "
        "autre : ce qui les distingue.",
    )
    estimate_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_ESTIMATE_MINUTES,
        description="Durée de travail estimée en minutes : celle que l'utilisateur donne, ou "
        "ton estimation s'il te la demande (alors estimate_by = lorakus).",
    )
    estimate_by: Literal["utilisateur", "lorakus"] = Field(
        default="utilisateur",
        description="Qui donne la durée : l'utilisateur, ou toi (lorakus) quand c'est ton "
        "estimation. La carte l'affiche.",
    )
    weight: float | None = Field(
        default=None,
        gt=0,
        le=100,
        description="Coefficient, seulement si l'utilisateur le donne.",
    )
    # Poses par _freeze, jamais montres au modele : ce que la carte montre est ce qui sera fait.
    titles: SkipJsonSchema[list[str]] = []
    waiting: SkipJsonSchema[list[uuid.UUID]] = []  # notes sans date : ils la recoivent
    sessions: SkipJsonSchema[list[int]] = []  # seances de revision posees pour chacun


def _weight(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _new(args: AddAssessmentIn, title: str) -> NewAssessment:
    return NewAssessment(
        kind=KIND[args.kind],
        title=title,
        due_on=args.due_on,
        weight=_weight(args.weight),
        estimate_minutes=args.estimate_minutes,
    )


def format_weight(weight: Decimal) -> str:
    """« 2 », « 0,5 », « 1,25 » : virgule francaise, sans zero inutile."""
    text = f"{weight:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _named(titles: Sequence[str]) -> str:
    """« A », « B » et 2 autres."""
    shown = ", ".join(f"« {title} »" for title in titles[:NAMED])
    more = len(titles) - NAMED
    return shown if more <= 0 else f"{shown} et {more} autre{'s' if more > 1 else ''}"


def undated_label(args: AddAssessmentIn) -> str | None:
    """Ce que la carte note « à préciser » : « maths : 2 devoirs », « TP 2 » ; None : datee."""
    if args.due_on is not None:
        return None
    what = args.title or args.kind
    if args.count > 1:
        what = f"{args.count} « {args.title} »" if args.title else f"{args.count} {args.kind}s"
    return inert(what if args.course is None else f"{args.course} : {what}")


async def _course(call: ToolCall, args: AddAssessmentIn) -> tuple[str | None, CourseView | None]:
    """Le nom dit (None : aucun), et le cours s'il existe deja."""
    if args.course is None:
        return None, None
    name = clean_course_name(args.course)
    return name, await find_course(call.session, name)


async def _freeze(call: ToolCall, args: AddAssessmentIn) -> AddAssessmentIn:
    """Avant la carte : ce qu'elle montre est ce qui sera fait. Ce que le modele aurait mis dans
    `titles`, `waiting` et `sessions` est remplace."""
    frozen = await _freeze_titles(call, args)
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    try:
        _, course = await _course(call, frozen)
        receiving = await _receiving(call, frozen, course)
    except AcademicError as error:
        raise ToolError(str(error)) from None
    sessions = await _sessions_of(call, frozen, receiving, today)
    return frozen.model_copy(update={"sessions": sessions})


async def _freeze_titles(call: ToolCall, args: AddAssessmentIn) -> AddAssessmentIn:
    """Les titres a noter, ou les devoirs sans date qui recoivent la leur."""
    try:
        base = clean_title(args.title or DEFAULT_TITLE[args.kind])
        name, course = await _course(call, args)
        new_course = name is not None and course is None
        if args.due_on is not None and not new_course:
            waiting = [
                found
                for found in await undated(call.session, InCourse(course.id if course else None))
                if found.kind == KIND[args.kind] and same_name(base, found.title)
            ]
            if len(waiting) > args.count:
                names = inert(_named([found.title for found in waiting]))
                raise NeedsTitleError(
                    f"{len(waiting)} attendent une date : {names}. "
                    "C'est lequel ? Si c'en est un autre, il lui faut un titre."
                )
            if len(waiting) == args.count:
                frozen = {"titles": [w.title for w in waiting], "waiting": [w.id for w in waiting]}
                return args.model_copy(update=frozen)
        titles = (
            [base]
            if args.count == 1
            else await numbered_titles(
                call.session, course.id if course else None, base, args.count
            )
        )
    except AcademicError as error:
        raise _refused(error) from None
    return args.model_copy(update={"titles": titles, "waiting": []})


async def _receiving(
    call: ToolCall, args: AddAssessmentIn, course: CourseView | None
) -> list[AssessmentView]:
    """Les devoirs de la carte qui attendent leur date, tous et tels qu'elle les montre (titre et
    cours), ou un refus. Par identifiant : l'ordre des verrous de `delete_course`."""
    if not args.waiting:
        return []
    where = InCourse(course.id if course else None)
    found = {view.id: view for view in await undated(call.session, where)}
    shown = dict(zip(args.waiting, args.titles, strict=True))
    if any(wanted not in found or found[wanted].title != shown[wanted] for wanted in shown):
        raise AcademicError("Ce devoir a changé entre-temps : redemande-le.")
    return [found[wanted] for wanted in sorted(shown)]


async def _sessions_of(
    call: ToolCall, args: AddAssessmentIn, receiving: Sequence[AssessmentView], today: date
) -> list[int]:
    """Combien de seances le clic pose, pour chaque examen de la carte (D-AQ) ; 0 : celui-la n'en
    recoit pas, sa tache est deja decoupee."""
    if args.kind != "examen" or args.due_on is None or args.due_on <= today:
        return []
    known = {view.title: view for view in receiving}
    counts: list[int] = []
    for title in args.titles:
        view = known.get(title)
        if view is not None and await is_cut(call.session, view):
            counts.append(0)
            continue
        minutes = args.estimate_minutes
        if minutes is None and view is not None:
            minutes = await known_minutes(call.session, view)
        counts.append(len(minutes_of(title, minutes)))
    return counts


def _sessions_line(args: AddAssessmentIn, today: date) -> list[str]:
    """Ce que le clic ajoute au plan : combien de seances, et des quand."""
    counts = [count for count in args.sessions if count]
    if args.due_on is None or not counts:
        return []
    if args.due_on <= today:  # confirmee le jour meme, ou apres
        return ["Sans séance de révision : il est trop tard"]
    due_on = args.due_on
    first = min(slots(first_day(due_on, n, 0, today), due_on, n)[0] for n in counts)
    whose = ""
    if len(counts) < len(args.titles):  # les autres sont deja decoupes
        chosen = [t for t, n in zip(args.titles, args.sessions, strict=True) if n]
        whose = f" pour {_named(chosen)}"
    return [revision_line(counts, first, today, whose=whose)]


class NeedsTitleError(AcademicError):
    """Peut-etre un autre devoir : le taire le perdrait, le code le dit toujours (D-AR)."""


def _refused(error: AcademicError) -> ToolError:
    return (ToldToolError if isinstance(error, NeedsTitleError) else ToolError)(str(error))


def _all_labels(args: AddAssessmentIn) -> str:
    """Son nom court : « maths : Devoir »."""
    what = _named(args.titles) if len(args.titles) > 1 else args.titles[0] if args.titles else ""
    return what if args.course is None else f"{args.course} : {what}"


async def _refusals(
    call: ToolCall, args: AddAssessmentIn
) -> tuple[str | None, CourseView | None, list[AssessmentView]]:
    """Ce qui rendrait la carte fausse, avant elle et au clic (AcademicError) ; rend le cours et
    les devoirs qui recoivent leur date."""
    course_name, course = await _course(call, args)
    receiving = await _receiving(call, args, course)
    for view in receiving:
        if await find_open_duplicate(
            call.session, view.course_id, view.title, args.due_on, except_id=view.id
        ):
            raise NeedsTitleError(
                f"« {inert(view.title)} » existe déjà à cette date. Si c'en est un autre, "
                "il lui faut un titre."
            )
    if receiving:
        return course_name, course, receiving
    if course_name is not None and course is None:
        count = await call.session.scalar(select(func.count()).select_from(Course))
        if (count or 0) >= MAX_COURSES:
            raise AcademicError(f"{MAX_COURSES} cours au plus : supprime-en un d'abord.")
        return course_name, course, receiving
    # Avant toute carte : une evaluation deja ouverte et identique n'en montre pas.
    for title in args.titles:
        if await find_open_duplicate(
            call.session, course.id if course else None, title, args.due_on
        ):
            raise NeedsTitleError(
                "Cette évaluation est déjà notée, avec la même échéance."
                if args.due_on
                else f"« {inert(title)} » est déjà noté, sans date. Si c'en est un "
                "autre, il lui faut un titre."
            )
    return course_name, course, receiving


async def _add_summary(call: ToolCall, args: AddAssessmentIn) -> str:
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    others: list[AssessmentView] = []
    try:
        clean_weight(_weight(args.weight))
        check_due(args.due_on, today, allow_past=False)
        course_name, course, receiving = await _refusals(call, args)
        if not receiving and (course_name is None or course is not None):
            # Une date dite sans cours : celui qui l'attend est peut-etre range dans un cours.
            anywhere = course_name is None and args.due_on is not None
            where = None if anywhere else InCourse(course.id if course else None)
            others = [v for v in await undated(call.session, where) if v.kind == KIND[args.kind]]
    except AcademicError as error:
        raise _refused(error) from None
    text = await _describe(call, args)
    if others:
        named = _named([task_title(view.course_name, view.title) for view in others])
        text = f"{text}\nEncore sans date : {named}"
    return text


async def _describe(call: ToolCall, args: AddAssessmentIn) -> str:
    """Tout ce que le clic ferait, sans rien refuser : une date passee s'y lit (D-AR)."""
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    course_name, course = await _course(call, args)
    weight = clean_weight(_weight(args.weight))
    exam = args.kind == "examen"
    titles = args.titles
    many = len(titles) > 1
    if args.waiting:
        what = f"Mettre la date de {len(titles)} {args.kind}s" if many else "Mettre la date"
    elif many:
        what = f"Ajouter {len(titles)} {args.kind}s"
    else:
        what = f"Ajouter un {args.kind}"
    when = "Date" if exam else "Échéance"
    if course is not None:
        place = f"Cours : {course.name}"
    else:
        place = "Sans cours" if course_name is None else f"Cours : {course_name} (nouveau cours)"
    due = NO_DATE
    if args.due_on is not None:
        passed = args.due_on < today
        near = "déjà passée" if passed else relative_day(args.due_on, today)
        due = f"{french_date(args.due_on)} ({near})"
    lines = [f"{what} : {', '.join(f'« {title} »' for title in titles)}", place, f"{when} : {due}"]
    if args.estimate_minutes is not None:
        by = " (estimation de Lorakus)" if args.estimate_by == "lorakus" else ""
        each = " chacun" if many else ""
        lines.append(f"Durée estimée : {duration(args.estimate_minutes)}{each}{by}")
    if exam and args.due_on is not None:
        lines += _sessions_line(args, today)
    if weight is not None:
        lines.append(f"Coefficient : {format_weight(weight)}")
    return "\n".join(lines)


async def _sessions_hold(
    call: ToolCall, args: AddAssessmentIn, receiving: Sequence[AssessmentView], today: date
) -> bool:
    """Les seances de la carte sont-elles encore celles que le clic poserait ? Le jour de
    l'examen, il n'y en a plus : la carte le dit."""
    if args.due_on is not None and args.due_on <= today:
        return True
    return args.sessions == await _sessions_of(call, args, receiving, today)


async def _check(call: ToolCall, args: AddAssessmentIn) -> None:
    """Au clic, jusqu'a 7 jours plus tard. Une date passee ne refuse rien : ce devoir serait
    perdu (D-AR)."""
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    try:
        if not args.titles:  # une carte d'avant cette version
            raise AcademicError("Cette carte n'est plus valable : redemande-la.")
        _, _, receiving = await _refusals(call, args)
        if not await _sessions_hold(call, args, receiving, today):
            raise AcademicError("Les révisions de cet examen ont changé : redemande-le.")
    except AcademicError as error:
        raise ToolError(str(error)) from None


# --------------------------------------------- une carte qui en remplace une autre (D-AR)
async def _place(call: ToolCall, args: AddAssessmentIn) -> str:
    """Le cours vise, quelle que soit la facon de l'ecrire ; vide : aucun."""
    name, course = await _course(call, args)
    return str(course.id) if course is not None else (name or "").casefold()


async def _revise(
    call: ToolCall, args: AddAssessmentIn, waiting: Sequence[WaitingCard]
) -> Revision:
    """« C'est pour vendredi » complete la carte sans date ; « non, jeudi » corrige celle de
    vendredi. Seulement si SON message le dit (said.py) et si une seule carte convient : sinon,
    les deux restent, et la nouvelle le dit. Un devoir en double se voit, un devoir perdu non."""
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    base = clean_title(args.title or DEFAULT_TITLE[args.kind])
    place = await _place(call, args)
    alike: list[tuple[WaitingCard, AddAssessmentIn]] = []
    for card in waiting:
        old: AddAssessmentIn = card.arguments
        named = all(same_name(base, title) for title in old.titles)
        if (old.kind, old.count) != (args.kind, args.count) or not (named and old.titles):
            continue
        if await _place(call, old) == place:
            alike.append((card, old))
    if len(alike) == 1 and args.due_on is not None:
        [(known, old)] = alike
        # Deux cartes pour le meme devoir deja note, ou aucune des deux : jamais un melange.
        about = [args.course or "", *old.titles]
        # Il vient d'en confirmer une autre : « non, vendredi » parle d'elle, sauf s'il nomme
        # celle-ci (« les maths, c'est vendredi »).
        this_one = not known.overtaken or names_it(call.said, about)
        if (
            this_one
            and old.waiting == args.waiting
            and gives_date(
                call.said, args.due_on, today, correcting=old.due_on is not None, about=about
            )
        ):
            return await _taking_over(call, args, known.id, old, today)
    note = ", ".join(
        f"{_all_labels(old)} ({NO_DATE if old.due_on is None else french_date(old.due_on)})"
        for _, old in alike[:NAMED]
    )
    return Revision(args, note=f"Aussi à confirmer : {note}" if note else None)


async def _taking_over(
    call: ToolCall, args: AddAssessmentIn, known: uuid.UUID, old: AddAssessmentIn, today: date
) -> Revision:
    """Le titre de l'ancienne, et sa duree et son coefficient s'il ne les a pas redits."""
    update: dict[str, Any] = {"title": old.title, "titles": old.titles}
    if args.estimate_minutes is None:
        update |= {"estimate_minutes": old.estimate_minutes, "estimate_by": old.estimate_by}
    if args.weight is None:
        update["weight"] = old.weight
    taken = args.model_copy(update=update)
    try:
        _, course = await _course(call, taken)
        receiving = await _receiving(call, taken, course)
    except AcademicError as error:
        raise _refused(error) from None
    sessions = await _sessions_of(call, taken, receiving, today)
    which = "sans date" if old.due_on is None else f"du {french_date(old.due_on)}"
    return Revision(
        taken.model_copy(update={"sessions": sessions}), known, f"Remplace la carte {which}"
    )


async def _add(call: ToolCall, args: AddAssessmentIn) -> dict[str, Any]:
    """Apres le clic : la date des devoirs qui l'attendaient ; sinon le cours s'il manque, puis les
    evaluations et leurs taches."""
    source = "assistant" if args.estimate_by == "lorakus" else "user"
    try:
        if not args.titles:  # une carte d'avant cette version
            raise AcademicError("Cette carte n'est plus valable : redemande-la.")
        today = local_today(call.ports.clock(), await user_timezone(call.session))
        name, course = await _course(call, args)
        receiving = await _receiving(call, args, course)
        if not await _sessions_hold(call, args, receiving, today):
            raise AcademicError("Les révisions de cet examen ont changé : redemande-le.")
        if receiving and args.due_on is not None:
            for view in receiving:
                await give_date(
                    call.session,
                    call.user_id,
                    view.id,
                    args.due_on,
                    weight=_weight(args.weight),
                    estimate_minutes=args.estimate_minutes,
                    estimate_source=source,
                    today=today,
                )
            return {"message": "Date enregistrée.", "id": str(receiving[0].id)}
        if name is not None and course is None:
            course = await add_course(call.session, call.user_id, name)
        created = [
            await add_assessment(
                call.session,
                call.user_id,
                course.id if course else None,
                _new(args, title),
                source_ref=call.origin,
                estimate_source=source,
                today=today,
            )
            for title in args.titles
        ]
    except AcademicError as error:
        raise _refused(error) from None
    except (CourseNotFoundError, AssessmentNotFoundError):
        raise ToolError("Ce cours ou ce devoir n'existe plus.") from None
    message = "Évaluation ajoutée." if len(created) == 1 else f"{len(created)} ajoutés."
    return {"message": message, "id": str(created[0].id)}


TOOLS: Final = [
    ToolSpec(
        "academic.add_assessment",
        "Propose d'ajouter un devoir ou un examen, avec ou sans cours (à préférer à une tâche "
        "simple dès qu'il s'agit d'un devoir à rendre ou d'un examen). Une carte "
        "s'affiche avec la date exacte, ou « à préciser » : rien n'est enregistré tant que "
        "l'utilisateur ne l'a pas confirmée. Une date dite plus tard pour un devoir déjà noté "
        "sans date se donne aussi ici (même cours, même titre).",
        "write",
        AddAssessmentIn,
        _add,
        summary=_add_summary,
        freeze=_freeze,
        undated=undated_label,
        lasting=Lasting(_all_labels, _describe, _check, revise=_revise),
    ),
]
