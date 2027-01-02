import type { AgendaEntry, DayBreak, PlanBlock, PlannedTask, Today } from "@/api/planning";

/** Ce qui remplit la journée : un créneau de l'agenda, une pause du cadre, un travail proposé. */
export type Moment = { start: string; end: string } & (
  | { kind: "event"; entry: AgendaEntry }
  | { kind: "break"; pause: DayBreak }
  | { kind: "block"; block: PlanBlock }
);

const at = (iso: string) => new Date(iso).getTime();

/** Le plan du jour ou du lendemain, dans l'ordre. */
export function blocks(plan: PlanBlock[]): Moment[] {
  return plan.map((block) => ({ kind: "block", start: block.starts_at, end: block.ends_at, block }));
}

/**
 * La journée coupée en trois, à l'heure où le serveur l'a calculée : passé, maintenant (le
 * premier commencé, un créneau d'abord), ensuite. Les journées entières n'ont pas d'heure.
 */
export function splitDay(data: Today): { past: Moment[]; live: Moment | undefined; next: Moment[] } {
  const now = at(data.generated_at);
  const all: Moment[] = [
    ...data.agenda.flatMap((entry): Moment[] =>
      entry.starts_at && entry.ends_at
        ? [{ kind: "event", start: entry.starts_at, end: entry.ends_at, entry }]
        : [],
    ),
    ...(data.frame?.breaks ?? []).map(
      (pause): Moment => ({ kind: "break", start: pause.starts_at, end: pause.ends_at, pause }),
    ),
    ...blocks(data.plan),
  ].sort((a, b) => at(a.start) - at(b.start));
  const started = all.filter((m) => at(m.start) <= now && at(m.end) > now);
  const live = started.find((m) => m.kind === "event") ?? started[0];
  return {
    past: all.filter((m) => at(m.end) <= now),
    live,
    next: all.filter((m) => at(m.end) > now && m !== live),
  };
}

/** Part déjà passée, entre 0 et 1. */
export function elapsed({ start, end }: Moment, now: string): number {
  return Math.min(1, Math.max(0, (at(now) - at(start)) / (at(end) - at(start))));
}

/** Le serveur nomme une tâche « Cours : titre » ou « Projet : titre » : ce nom se lit à part, sous le titre. */
export function names({ title, group }: Pick<PlannedTask, "title" | "group">): Names {
  const session = SESSION.exec(title);
  const start = group === null ? "" : `${group.name} : `; // une étape n'a que son titre
  const bare = (text: string) => (start !== "" && text.startsWith(start) ? text.slice(start.length) : text);
  return {
    title: session?.[1] && session[2] ? `Réviser ${bare(session[1])}` : bare(title),
    from: group?.name,
    rank: session?.[2],
  };
}

export interface Names {
  title: string;
  from: string | undefined;
  /** « 2 sur 4 » : le rang d'une séance de révision. */
  rank: string | undefined;
}

/** Le titre que le serveur donne à une séance de révision (academic/sessions.py). */
const SESSION = /^Réviser (.+) \((\d+ sur \d+)\)$/;
