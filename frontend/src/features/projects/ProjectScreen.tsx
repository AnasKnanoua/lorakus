import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { useState } from "react";

import {
  completeProjectTask,
  finishProject,
  removeProject,
  removeProjectTask,
  type ProgressPoint,
  type Project,
  type ProjectTask,
} from "@/api/projects";
import { FinishSheet } from "@/components/FinishSheet";
import { Button } from "@/components/ui/button";
import { Fold, Group, List, Row, RowButton, TaskRow, type Kind } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { daysBetween, duration, longDate, shortDay } from "@/lib/format";
import { hues } from "@/lib/hues";
import { projectsQuery, todayQuery } from "@/lib/queries";

import { AddStep } from "./AddStep";
import { AboutPoint, PastProgress, ProgressBlock } from "./Progress";
import { Loaded, openSteps, useRefresh } from "./shared";

const LONG_LEAD = 140;

/**
 * Un projet (D-AC) : sa prochaine étape à part, où il en est (D-AG), puis les étapes suivantes. Chaque étape a sa tâche dans Ma
 * journée : la terminer ici la termine là-bas, et inversement.
 */
export function ProjectScreen({ projectId }: { projectId: string }) {
  const active = useQuery(projectsQuery("active"));
  const project = active.data?.find((p) => p.id === projectId);
  return (
    <>
      <TopBar back={false} />
      <Page title={project?.name ?? "Projet"} lead={project?.description && <Lead text={project.description} />}>
        <Loaded query={active} what="ce projet">
          {(items) =>
            project ? (
              <Steps project={project} kind={hues(items.map((p) => p.id)).get(project.id) ?? "project"} />
            ) : (
              <p className="px-4 text-ink-muted">Ce projet est terminé, ou n'existe plus.</p>
            )
          }
        </Loaded>
      </Page>
    </>
  );
}

/** Une longue description (souvent une idée devenue projet) reste à trois lignes, jusqu'à ce qu'on la demande. */
function Lead({ text }: { text: string }) {
  const [whole, setWhole] = useState(text.length <= LONG_LEAD);
  return (
    <>
      <span className={cn("[overflow-wrap:anywhere]", !whole && "line-clamp-3")}>{text}</span>
      {!whole && (
        <button
          type="button"
          className="-ml-2 flex min-h-12 items-center px-2 font-medium text-accent"
          onClick={() => {
            setWhole(true);
          }}
        >
          Tout lire
        </button>
      )}
    </>
  );
}

interface OpenStep {
  step: ProjectTask;
  finishing: boolean;
}

function Steps({ project, kind }: { project: Project; kind: Kind }) {
  const [shown, setShown] = useState<OpenStep | null>(null);
  const [point, setPoint] = useState<ProgressPoint | null>(null);
  const [adding, setAdding] = useState(false);
  // Le jour vient du serveur ; sans lui, les dates s'écrivent en entier.
  const today = useQuery(todayQuery).data?.day;
  const [first, ...others] = openSteps(project);
  const done = project.tasks.filter((t) => t.status === "done");
  const row = (step: ProjectTask) => (
    <TaskRow
      key={step.id}
      title={step.title}
      detail={step.estimate_minutes === null ? undefined : duration(step.estimate_minutes)}
      late={step.overdue}
      time={step.due_on === null ? undefined : shortDay(step.due_on, today === undefined ? undefined : daysBetween(today, step.due_on))}
      lateTime={step.overdue}
      kind={kind}
      onFinish={() => {
        setShown({ step, finishing: true });
      }}
      onOpen={() => {
        setShown({ step, finishing: false });
      }}
    />
  );
  const close = () => {
    setShown(null);
  };
  return (
    <>
      {project.idle_days !== null && <p className="px-4 text-ink-muted">En pause : rien depuis {project.idle_days} jours.</p>}
      {first && (
        <Group title="Prochaine étape">
          <List label="Prochaine étape">{row(first)}</List>
        </Group>
      )}
      <ProgressBlock project={project} onOpen={setPoint} />
      {others.length > 0 && (
        <Group title="Ensuite">
          <List label="Ensuite">{others.map(row)}</List>
        </Group>
      )}
      <List>
        <RowButton
          onClick={() => {
            setAdding(true);
          }}
        >
          <Plus aria-hidden="true" />
          Ajouter une étape
        </RowButton>
      </List>
      <Fold title="Terminé" count={done.length}>
        {done.map((step) => (
          <Row key={step.id} title={step.title} />
        ))}
      </Fold>
      <PastProgress points={project.progress.slice(1)} onOpen={setPoint} />
      <ProjectActions project={project} />
      <AddStep project={project} open={adding} onOpenChange={setAdding} />
      <SheetFor value={shown} onClose={close}>
        {({ step, finishing }) =>
          finishing ? (
            <FinishSheet
              title={step.title}
              onFinish={(minutes) => completeProjectTask(step.id, minutes)}
              onDone={close}
            />
          ) : (
            <AboutStep step={step} onShow={setShown} />
          )
        }
      </SheetFor>
      <SheetFor
        value={point}
        onClose={() => {
          setPoint(null);
        }}
      >
        {(said) => (
          <AboutPoint
            point={said}
            onDone={() => {
              setPoint(null);
            }}
          />
        )}
      </SheetFor>
    </>
  );
}

function AboutStep({ step, onShow }: { step: ProjectTask; onShow: (next: OpenStep | null) => void }) {
  const refresh = useRefresh();
  const [removing, setRemoving] = useState(false);
  return (
    <Sheet title={step.title}>
      {step.estimate_minutes !== null && (
        <p className="mt-1.5 text-ink-muted">Environ {duration(step.estimate_minutes)}.</p>
      )}
      {step.due_on !== null && (
        <p className={cn("mt-1", step.overdue ? "text-danger" : "text-ink-muted")}>
          {step.overdue ? "En retard : pour" : "Pour"} {longDate(step.due_on)}.
        </p>
      )}
      <Button
        className="mt-5 w-full"
        onClick={() => {
          onShow({ step, finishing: true });
        }}
      >
        J'ai fini
      </Button>
      <Button
        variant="danger-quiet"
        className="mt-2.5 w-full"
        onClick={() => {
          setRemoving(true);
        }}
      >
        Supprimer
      </Button>
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Supprimer « ${step.title} » ?`}
        description="Elle disparaît aussi de ta journée."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await removeProjectTask(step.id);
          onShow(null);
          void refresh();
        }}
      />
    </Sheet>
  );
}

function ProjectActions({ project }: { project: Project }) {
  const refresh = useRefresh();
  const navigate = useNavigate();
  const [asked, setAsked] = useState<"finish" | "remove" | null>(null);
  const leave = async () => {
    await navigate({ to: "/projets" });
    await refresh();
  };
  const close = (open: boolean) => {
    if (!open) setAsked(null);
  };
  const { open_tasks: left } = project;
  return (
    <>
      <List>
        <RowButton
          onClick={() => {
            setAsked("finish");
          }}
        >
          Terminer le projet
        </RowButton>
        <RowButton
          tone="danger"
          onClick={() => {
            setAsked("remove");
          }}
        >
          Supprimer le projet
        </RowButton>
      </List>
      <ConfirmDialog
        open={asked === "finish"}
        onOpenChange={close}
        tone="plain"
        title={`Terminer « ${project.name} » ?`}
        description={
          left === 0
            ? "Il rejoint tes projets terminés."
            : left === 1
              ? "Sa dernière étape sera terminée aussi, ici et dans ta journée."
              : `Ses ${String(left)} étapes ouvertes seront terminées aussi, ici et dans ta journée.`
        }
        confirmLabel="Terminer"
        failure="Impossible de terminer ce projet. Réessaie."
        onConfirm={async () => {
          await finishProject(project.id);
          await leave();
        }}
      />
      <ConfirmDialog
        open={asked === "remove"}
        onOpenChange={close}
        title={`Supprimer « ${project.name} » ?`}
        description="Ses étapes sont supprimées aussi, ici et dans ta journée, terminées ou non."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await removeProject(project.id);
          await leave();
        }}
      />
    </>
  );
}
