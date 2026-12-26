import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useId, useState } from "react";

import {
  AcademicDisabledError,
  AcademicRefusedError,
  addCourse,
  enableAcademic,
  removeCourse,
  type Assessment,
  type Course,
} from "@/api/academic";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, Fold, Group, List, Row, RowButton, TaskRow, type Kind } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Placeholder } from "@/components/ui/placeholder";
import { Sheet } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { duration, localDay, shortDay } from "@/lib/format";
import { hues } from "@/lib/hues";
import { assessmentsQuery, coursesQuery } from "@/lib/queries";

import { AssessmentSheet, type OpenAssessment } from "./AssessmentSheet";

const WEEK_DAYS = 7;

/**
 * Cours (PR 46, D-AC) : les devoirs et les examens, du plus pressé au plus lointain. Une ligne dit
 * le strict nécessaire ; la toucher ouvre le reste. « Devoir », en bas, en note un. Chaque
 * évaluation a sa tâche : la terminer ici termine la tâche, et inversement.
 */
export function AcademicScreen() {
  const courses = useQuery(coursesQuery);
  const open = useQuery(assessmentsQuery("open"));
  const done = useQuery(assessmentsQuery("done"));
  const disabled = courses.error instanceof AcademicDisabledError;
  return (
    <>
      <TopBar back={false} />
      <Page title="Cours">
        {disabled ? (
          <EnableAcademic />
        ) : courses.isPending || open.isPending || done.isPending ? (
          <Placeholder className="h-80" />
        ) : courses.isError || open.isError ? (
          <p role="alert" className="text-danger">
            Impossible de charger tes cours. Réessaie dans un instant.
          </p>
        ) : courses.data.length === 0 ? (
          <Card>
            <h2 className="text-lg font-bold">Commence par un cours</h2>
            <p className="mt-1 mb-4 text-ink-muted">Un devoir ou un examen va toujours avec un cours.</p>
            <CourseForm />
          </Card>
        ) : (
          <Assessments open={open.data} courses={courses.data} />
        )}
      </Page>
    </>
  );
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["academic"] });
}

function EnableAcademic() {
  const refresh = useRefresh();
  const enable = useMutation({ mutationFn: enableAcademic, onSuccess: refresh });
  return (
    <Card>
      <h2 className="text-lg font-bold">Active les cours</h2>
      <p className="mt-1 text-ink-muted">Une seule fois. Tu pourras noter tes devoirs et tes examens.</p>
      <Button
        className="mt-4 w-full"
        disabled={enable.isPending}
        onClick={() => {
          enable.mutate();
        }}
      >
        Activer
      </Button>
      {enable.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          L'activation a échoué. Réessaie dans un instant.
        </p>
      )}
    </Card>
  );
}

function Assessments({ open, courses }: { open: Assessment[]; courses: Course[] }) {
  const [shown, setShown] = useState<OpenAssessment | null>(null);
  const given = hues(courses.map((c) => c.id));
  // L'ordre des dates vient du serveur ; ici, on coupe seulement la liste en trois.
  const late = open.filter((a) => a.overdue);
  const week = open.filter((a) => !a.overdue && a.days_left <= WEEK_DAYS);
  const later = open.filter((a) => !a.overdue && a.days_left > WEEK_DAYS);
  const group = (title: string, items: Assessment[], tone?: "danger") =>
    items.length > 0 && (
      <Group title={title} {...(tone && { tone })}>
        <List label={title}>
          {items.map((a) => (
            <TaskRow
              key={a.id}
              title={a.title}
              from={a.course_name}
              tag={a.kind === "exam" ? "Examen" : undefined}
              detail={a.estimate_minutes === null ? undefined : duration(a.estimate_minutes)}
              time={shortDay(a.due_on, a.days_left)}
              lateTime={a.overdue}
              kind={given.get(a.course_id) ?? "course"}
              onFinish={() => {
                setShown({ item: a, step: "finish" });
              }}
              onOpen={() => {
                setShown({ item: a, step: "about" });
              }}
            />
          ))}
        </List>
      </Group>
    );
  return (
    <>
      {open.length === 0 && <p className="px-4 text-ink-muted">Rien à rendre pour l'instant.</p>}
      {group("En retard", late, "danger")}
      {group("7 prochains jours", week)}
      {group("Plus tard", later)}
      <div className="flex flex-col gap-3">
        <Done />
        <Courses items={courses} given={given} />
      </div>
      <AssessmentSheet shown={shown} onShow={setShown} />
    </>
  );
}

function Done() {
  const done = useQuery(assessmentsQuery("done"));
  if (done.isError) {
    return (
      <p role="alert" className="px-4 text-sm text-danger">
        Impossible de charger ce que tu as terminé.
      </p>
    );
  }
  return (
    <Fold title="Terminés" count={done.data?.length ?? 0}>
      {done.data?.map((a) => (
        <Row
          key={a.id}
          title={a.title}
          detail={[a.course_name, a.completed_at && `terminé le ${shortDay(localDay(a.completed_at))}`]
            .filter(Boolean)
            .join(" · ")}
        />
      ))}
    </Fold>
  );
}

// ------------------------------------------------------------------ cours
function Courses({ items, given }: { items: Course[]; given: Map<string, Kind> }) {
  const refresh = useRefresh();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Course | null>(null);
  return (
    <>
      <Fold title="Mes cours" count={items.length}>
        {items.map((course) => (
          <Row
            key={course.id}
            title={course.name}
            dot={given.get(course.id)}
            action={
              <Button
                variant="quiet"
                size="sm"
                aria-label={`Supprimer le cours ${course.name}`}
                onClick={() => {
                  setRemoving(course);
                }}
              >
                Supprimer
              </Button>
            }
          />
        ))}
        <RowButton
          onClick={() => {
            setAdding(true);
          }}
        >
          <Plus aria-hidden="true" />
          Ajouter un cours
        </RowButton>
      </Fold>
      <Dialog.Root open={adding} onOpenChange={setAdding}>
        <Sheet title="Ajouter un cours">
          <div className="mt-4">
            <CourseForm
              onAdded={() => {
                setAdding(false);
              }}
            />
          </div>
        </Sheet>
      </Dialog.Root>
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(isOpen) => {
          if (!isOpen) setRemoving(null);
        }}
        title={`Supprimer « ${removing?.name ?? ""} » ?`}
        description="Ses devoirs, ses examens et leurs tâches sont supprimés aussi, terminés ou non."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          if (removing) await removeCourse(removing.id);
          setRemoving(null);
          await refresh();
        }}
      />
    </>
  );
}

function CourseForm({ onAdded }: { onAdded?: () => void }) {
  const refresh = useRefresh();
  const id = useId();
  const [name, setName] = useState("");
  const add = useMutation({
    mutationFn: () => addCourse(name),
    onSuccess: async () => {
      onAdded?.();
      await refresh();
    },
  });
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        add.mutate();
      }}
      className="flex flex-col gap-2"
    >
      <label htmlFor={id} className="text-sm text-ink-muted">
        Nom du cours
      </label>
      <Input
        id={id}
        value={name}
        maxLength={80}
        required
        autoFocus={onAdded !== undefined}
        autoComplete="off"
        placeholder="Statistiques"
        onChange={(e) => {
          setName(e.target.value);
        }}
      />
      {add.isError && (
        <p role="alert" className="text-sm text-danger">
          {add.error instanceof AcademicRefusedError ? add.error.message : "Ça n'a pas marché. Réessaie."}
        </p>
      )}
      <Button type="submit" className="mt-2 w-full" disabled={add.isPending || !name.trim()}>
        Ajouter
      </Button>
    </form>
  );
}
