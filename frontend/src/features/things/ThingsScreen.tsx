import { useQuery } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import { BookOpenCheck, CalendarDays, Folder, GraduationCap, Lightbulb, Settings, Sunrise, type LucideIcon } from "lucide-react";
import { useId } from "react";

import { ModuleDisabledError } from "@/api/client";
import type { NextTask } from "@/api/planning";
import { Button } from "@/components/ui/button";
import { Badge, List, RowLink, type Kind } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { duration, weekday } from "@/lib/format";
import { assessmentsQuery, factsQuery, ideasQuery, morningQuery, nextQuery, projectsQuery, revisionQuery } from "@/lib/queries";
import { useStartTask } from "@/lib/useStartTask";

/** Ce qu'une tuile dit de ses choses : un état en mots, rouge seulement pour un retard. */
interface Status {
  text: string;
  late?: boolean;
}

function late(count: number): Status | undefined {
  return count > 0 ? { text: `${String(count)} en retard`, late: true } : undefined;
}

/**
 * Mes choses (D-AC), l'accueil : la première chose à faire, une tuile par sorte de chose, puis le
 * reste. Chaque tuile ouvre sa page. Un état absent (lecture ratée) n'empêche pas d'y aller.
 */
export function ThingsScreen() {
  const next = useQuery(nextQuery);
  const homework = useQuery(assessmentsQuery("open"));
  const projects = useQuery(projectsQuery("active"));
  const ideas = useQuery(ideasQuery("inbox"));
  const revision = useQuery(revisionQuery);
  const facts = useQuery(factsQuery);
  const morning = useQuery(morningQuery);

  const first = next.data?.[0];
  const summary = morning.data?.[0];
  const pending = facts.data?.filter((f) => f.status === "proposed").length ?? 0;
  /** L'état, ou « à activer » si le module est éteint ; rien pendant la lecture ou après un échec. */
  function status<T>(query: { data: T | undefined; error: Error | null }, say: (data: T) => Status) {
    if (query.error instanceof ModuleDisabledError) return { text: "à activer" };
    return query.data === undefined ? undefined : say(query.data);
  }

  return (
    <>
      <TopBar />
      <Page title="Mes choses">
        {first && <First key={first.id} task={first} />}
        <div className="grid grid-cols-2 gap-3">
          <Tile
            to="/academic"
            kind="course"
            icon={GraduationCap}
            label="Cours"
            status={status(
              homework,
              (list) =>
                late(list.filter((a) => a.overdue).length) ?? {
                  text: list.length > 0 ? `${String(list.length)} à rendre` : "rien à rendre",
                },
            )}
          />
          <Tile
            to="/projets"
            hash="en-cours"
            kind="project"
            icon={Folder}
            label="Projets"
            status={status(
              projects,
              (list) =>
                late(list.flatMap((p) => p.tasks).filter((t) => t.overdue).length) ?? {
                  text: list.length > 0 ? `${String(list.length)} en cours` : "aucun en cours",
                },
            )}
          />
          <Tile
            to="/projets"
            kind="idea"
            icon={Lightbulb}
            label="Idées"
            status={status(ideas, (list) => ({
              text: list.length === 0 ? "aucune" : list.length === 1 ? "1 notée" : `${String(list.length)} notées`,
            }))}
          />
          <Tile
            to="/revisions"
            kind="revision"
            icon={BookOpenCheck}
            label="Révisions"
            status={status(revision, (r) => ({
              text: r.url === null ? "à régler" : r.done_today ? "faites" : "à faire",
            }))}
          />
        </div>
        <List>
          {summary && (
            <RowLink to="/resume" badge={{ kind: "course", icon: Sunrise }} detail={weekday(summary.day)}>
              Résumé du matin
            </RowLink>
          )}
          <RowLink to="/calendriers" badge={{ kind: "accent", icon: CalendarDays }}>
            Calendriers
          </RowLink>
          <RowLink
            to="/reglages"
            badge={{ kind: "plain", icon: Settings }}
            detail={pending > 0 ? `${String(pending)} à confirmer` : undefined}
          >
            Réglages
          </RowLink>
        </List>
      </Page>
    </>
  );
}

/** La première chose à faire, la même que « Quoi faire » : on la commence d'ici, sans autre page. */
function First({ task }: { task: NextTask }) {
  const id = useId();
  const start = useStartTask(task);
  return (
    <section aria-labelledby={id} className="rounded-[1.75rem] bg-raised p-5">
      <p className="font-semibold text-accent [overflow-wrap:anywhere]">
        {/* L'heure du plan, écrite par le serveur, quand ce n'est pas pour maintenant. */}
        {start.isSuccess ? "C'est parti" : (task.planned?.replace(/\.$/, "") ?? "À faire en premier")}
      </p>
      <h2 id={id} className="mt-1.5 text-xl font-bold text-balance [overflow-wrap:anywhere]">
        {task.title}
      </h2>
      <p className="mt-1 text-ink-muted [overflow-wrap:anywhere]">
        {start.isSuccess ? (
          <span role="status">{start.data && "Plus de notification pour ce rappel. "}Tu peux fermer Lorakus.</span>
        ) : (
          <>
            <span className={cn(task.overdue && "text-danger")}>{task.reason}</span>
            {task.estimate_minutes !== null && ` Environ ${duration(task.estimate_minutes)}.`}
          </>
        )}
      </p>
      {!start.isSuccess && (
        <Button
          className="mt-4 w-full"
          disabled={start.isPending}
          onClick={() => {
            start.mutate();
          }}
        >
          Je commence
        </Button>
      )}
      {start.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          Ça n'a pas marché. Réessaie.
        </p>
      )}
    </section>
  );
}

function Tile({
  to,
  hash,
  kind,
  icon,
  label,
  status,
}: {
  to: NonNullable<LinkProps["to"]>;
  hash?: string;
  kind: Kind;
  icon: LucideIcon;
  label: string;
  status: Status | undefined;
}) {
  return (
    <Link
      to={to}
      {...(hash ? { hash } : {})}
      className="flex min-h-29 flex-col items-start rounded-[1.375rem] bg-raised px-4 py-3.5 transition-transform duration-150 active:scale-[0.97]"
    >
      <Badge kind={kind} icon={icon} />
      <span className="mt-2.5 font-semibold">{label}</span>{" "}
      {/* La place est gardée pendant la lecture : la tuile ne grandit pas sous le doigt. */}
      <span className={cn("min-h-5 text-sm", status?.late ? "text-danger" : "text-ink-muted")}>{status?.text}</span>
    </Link>
  );
}
