import { useQuery } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import { Bell, BookOpenCheck, CalendarDays, Folder, GraduationCap, Lightbulb, Settings, Sunrise, type LucideIcon } from "lucide-react";
import { useId } from "react";

import { ModuleDisabledError } from "@/api/client";
import type { NextTask } from "@/api/planning";
import { Button } from "@/components/ui/button";
import { Badge, List, RowLink, type Kind } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Bars } from "@/components/ui/placeholder";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { duration, weekday } from "@/lib/format";
import { assessmentsQuery, factsQuery, ideasQuery, morningQuery, nextQuery, projectsQuery, revisionQuery, upcomingQuery } from "@/lib/queries";
import { useStartTask } from "@/lib/useStartTask";

/** Garde la hauteur d'un détail pas encore lu. */
const BLANK = "\u00a0";

/** Ce qu'une tuile dit de ses choses : un état en mots, rouge seulement pour un retard. */
interface Status {
  text: string;
  late?: boolean;
}

function late(count: number): Status | undefined {
  return count > 0 ? { text: `${String(count)} en retard`, late: true } : undefined;
}

function count(upcoming: number): string {
  return upcoming === 0 ? "aucun à venir" : `${String(upcoming)} à venir`;
}

/**
 * Mes choses (D-AC), l'accueil : la première chose à faire, une tuile par sorte de chose, puis le
 * reste. Chaque tuile ouvre sa page. Un état absent (lecture ratée) n'empêche pas d'y aller. Chaque
 * chose a sa place dès l'ouverture : les réponses la remplissent, sans rien déplacer.
 */
export function ThingsScreen() {
  const homework = useQuery(assessmentsQuery("open"));
  const projects = useQuery(projectsQuery("active"));
  const ideas = useQuery(ideasQuery("inbox"));
  const revision = useQuery(revisionQuery);
  const facts = useQuery(factsQuery);
  const morning = useQuery(morningQuery);
  const reminders = useQuery(upcomingQuery);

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
        <First />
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
            to="/idees"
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
          <RowLink
            to="/rappels"
            badge={{ kind: "alert", icon: Bell }}
            detail={reminders.data ? count(reminders.data.upcoming.length) : BLANK}
          >
            Rappels
          </RowLink>
          {/* Toujours là, avec son détail : une ligne qui arrive ou qui grandit décalerait les autres. */}
          <RowLink
            to="/resume"
            badge={{ kind: "course", icon: Sunrise }}
            detail={summary ? weekday(summary.day) : morning.data ? "rien à lire" : BLANK}
          >
            Résumé du matin
          </RowLink>
          <RowLink to="/calendriers" badge={{ kind: "accent", icon: CalendarDays }}>
            Calendriers
          </RowLink>
          <RowLink
            to="/reglages"
            badge={{ kind: "plain", icon: Settings }}
            detail={pending > 0 ? `${String(pending)} à confirmer` : "mémoire, notifications, données"}
          >
            Réglages
          </RowLink>
        </List>
      </Page>
    </>
  );
}

/**
 * La première chose à faire, la même que « Quoi faire ». Le bloc a une seule taille, dès l'ouverture et
 * quoi qu'il arrive : rien ne glisse sous le doigt quand la réponse vient, ni quand elle ne vient pas.
 */
function First() {
  const next = useQuery(nextQuery);
  const task = next.data?.[0];
  if (task) return <Task key={task.id} task={task} />;
  return (
    <section aria-label="À faire en premier" aria-busy={next.isPending} className={FIRST}>
      {next.isPending ? (
        <>
          <span className="sr-only">Chargement…</span>
          <Bars />
        </>
      ) : next.isError ? (
        <>
          <p role="alert">Ta première chose à faire n'a pas pu être lue. Vérifie ta connexion.</p>
          <Button
            variant="secondary"
            className="mt-auto w-full"
            disabled={next.isFetching}
            onClick={() => void next.refetch()}
          >
            Réessayer
          </Button>
        </>
      ) : (
        <p className="my-auto text-center text-ink-muted">Rien à faire pour l'instant.</p>
      )}
    </section>
  );
}

const FIRST = "flex h-62 flex-col rounded-[1.75rem] bg-raised p-5";

/** On la commence d'ici, sans autre page. Deux lignes au plus par texte : « Quoi faire » dit tout. */
function Task({ task }: { task: NextTask }) {
  const id = useId();
  const start = useStartTask(task);
  return (
    <section aria-labelledby={id} className={FIRST}>
      <p className="truncate font-semibold text-accent">
        {/* L'heure du plan, écrite par le serveur, quand ce n'est pas pour maintenant. */}
        {start.isSuccess ? "C'est parti" : (task.planned?.replace(/\.$/, "") ?? "À faire en premier")}
      </p>
      <h2 id={id} className="mt-1.5 line-clamp-2 text-xl font-bold text-balance [overflow-wrap:anywhere]">
        {task.title}
      </h2>
      {start.isError ? (
        <p role="alert" className="mt-1 text-danger">
          Ça n'a pas marché. Réessaie.
        </p>
      ) : (
        <p className="mt-1 line-clamp-2 text-ink-muted [overflow-wrap:anywhere]">
          {start.isSuccess ? (
            <span role="status">{start.data && "Plus de notification pour ce rappel. "}Tu peux fermer Lorakus.</span>
          ) : (
            <>
              <span className={cn(task.overdue && "text-danger")}>{task.reason}</span>
              {task.estimate_minutes !== null && ` Environ ${duration(task.estimate_minutes)}.`}
            </>
          )}
        </p>
      )}
      {!start.isSuccess && (
        <Button
          className="mt-auto w-full"
          disabled={start.isPending}
          onClick={() => {
            start.mutate();
          }}
        >
          Je commence
        </Button>
      )}
    </section>
  );
}

function Tile({
  to,
  kind,
  icon,
  label,
  status,
}: {
  to: NonNullable<LinkProps["to"]>;
  kind: Kind;
  icon: LucideIcon;
  label: string;
  status: Status | undefined;
}) {
  return (
    <Link
      to={to}
      className="flex min-h-29 flex-col items-start rounded-[1.375rem] bg-raised px-4 py-3.5 transition-[scale] active:scale-[0.97]"
    >
      <Badge kind={kind} icon={icon} />
      <span className="mt-2.5 font-semibold">{label}</span>{" "}
      {/* La place est gardée pendant la lecture : la tuile ne grandit pas sous le doigt. */}
      <span className={cn("min-h-5 text-sm", status?.late ? "text-danger" : "text-ink-muted")}>{status?.text}</span>
    </Link>
  );
}
