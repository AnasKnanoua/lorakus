import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import { useState } from "react";

import { reopenProject, type Project } from "@/api/projects";
import { ReopenSheet } from "@/components/ReopenSheet";
import { Fold, Group, KINDS, List, RowOpen, type Kind } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { SheetFor } from "@/components/ui/sheet";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { localDay, longDate, shortDay } from "@/lib/format";
import { hues } from "@/lib/hues";
import { projectsQuery } from "@/lib/queries";

import { Loaded, openSteps } from "./shared";

/**
 * Projets (PR 51, D-AC) : un projet par ligne, avec sa prochaine étape et rien d'autre ; le toucher
 * ouvre sa page. « Projet », en bas, en crée un. « En pause » : rien depuis deux semaines, d'après
 * le serveur. Les idées ont leur page.
 */
export function ProjectsScreen() {
  const active = useQuery(projectsQuery("active"));
  return (
    <>
      <TopBar back={false} />
      <Page title="Projets">
        <Loaded query={active} what="tes projets">
          {(items) => <Projects items={items} />}
        </Loaded>
      </Page>
    </>
  );
}

function Projects({ items }: { items: Project[] }) {
  const given = hues(items.map((p) => p.id));
  const group = (title: string, projects: Project[]) =>
    projects.length > 0 && (
      <Group title={title}>
        <List label={title}>
          {projects.map((project) => (
            <ProjectRow key={project.id} project={project} kind={given.get(project.id) ?? "project"} />
          ))}
        </List>
      </Group>
    );
  return (
    <>
      {items.length === 0 && <p className="px-4 text-ink-muted">Aucun projet en cours.</p>}
      {group("En cours", items.filter((p) => p.idle_days === null))}
      {group("En pause", items.filter((p) => p.idle_days !== null))}
      <Done />
    </>
  );
}

function ProjectRow({ project, kind }: { project: Project; kind: Kind }) {
  const total = project.open_tasks + project.done_tasks;
  const next = openSteps(project)[0];
  return (
    <li className="border-line not-first:border-t">
      <Link
        to="/projets/$projectId"
        params={{ projectId: project.id }}
        className="flex items-center gap-2.5 py-4 pr-3 pl-4.5 transition-colors hover:bg-hover focus-visible:-outline-offset-3"
      >
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-[1.1875rem] leading-6 font-semibold [overflow-wrap:anywhere]">
            {project.name}
          </span>{" "}
          {/* Le compte est écrit dessous : la barre n'est là que pour l'œil. */}
          <span aria-hidden="true" className="my-2 block h-1.5 overflow-hidden rounded-full bg-soft">
            <span
              className={cn("block h-full rounded-full", KINDS[kind])}
              style={{ width: total === 0 ? 0 : `${String(Math.round((100 * project.done_tasks) / total))}%` }}
            />
          </span>
          <span className="flex items-baseline gap-2.5 text-sm">
            <span className="line-clamp-2 min-w-0 flex-1 text-ink-muted [overflow-wrap:anywhere]">
              {next?.title ?? (total === 0 ? "Aucune étape" : "Tout est fait")}
            </span>{" "}
            {next?.overdue ? (
              <span className="shrink-0 text-danger">en retard</span>
            ) : (
              total > 0 && (
                <span className="shrink-0 tabular-nums">
                  {project.done_tasks} sur {total}
                </span>
              )
            )}
          </span>
        </span>
        <ChevronRight aria-hidden="true" className="size-6 shrink-0 text-ink-muted opacity-60" />
      </Link>
    </li>
  );
}

function Done() {
  const done = useQuery(projectsQuery("done"));
  const [shown, setShown] = useState<Project | null>(null);
  const close = () => {
    setShown(null);
  };
  if (done.isError) {
    return (
      <p role="alert" className="px-4 text-sm text-danger">
        Impossible de charger les projets terminés.
      </p>
    );
  }
  return (
    <>
      <Fold title="Terminés" count={done.data?.length ?? 0}>
        {done.data?.map((project) => (
          <RowOpen
            key={project.id}
            {...(project.finished_at && { detail: `terminé le ${shortDay(localDay(project.finished_at))}` })}
            onClick={() => {
              setShown(project);
            }}
          >
            {project.name}
          </RowOpen>
        ))}
      </Fold>
      <SheetFor value={shown} onClose={close}>
        {(project) => (
          <ReopenSheet
            title={project.name}
            about={`Terminé ${longDate(localDay(project.finished_at ?? ""))}.`}
            help={comingBack(project)}
            action="Remettre en cours"
            said="Le projet est de nouveau en cours."
            onReopen={() => reopenProject(project.id)}
            onDone={close}
          />
        )}
      </SheetFor>
    </>
  );
}

/** Les étapes que la fin du projet avait terminées redeviennent à faire ; les autres restent finies. */
function comingBack({ tasks, finished_at }: Project): string {
  const count = tasks.filter((t) => t.completed_at === finished_at).length;
  if (count === 0) return "Ses étapes restent terminées.";
  return count === 1
    ? "L'étape terminée avec lui redevient à faire."
    : `Les ${String(count)} étapes terminées avec lui redeviennent à faire.`;
}
