import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type Dispatch, type SetStateAction } from "react";

import {
  AcademicRefusedError,
  completeAssessment,
  planSessions,
  removeAssessment,
  reopenAssessment,
  updateAssessment,
  type Assessment,
  type AssessmentKind,
} from "@/api/academic";
import { completeTask, reopenTask } from "@/api/planning";
import { DateSheet, DayPicker } from "@/components/DateSheet";
import { FinishSheet } from "@/components/FinishSheet";
import { ReopenSheet } from "@/components/ReopenSheet";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Choice, Choices } from "@/components/ui/choice";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { cn } from "@/lib/cn";
import { daysBetween, duration, hoursToMinutes, localDay, longDate, minutesToHours, relativeDay, weight } from "@/lib/format";
import { coursesQuery } from "@/lib/queries";

import { CourseSheet } from "./CourseSheet";

export interface OpenAssessment {
  item: Assessment;
  step: "about" | "date" | "finish" | "session" | "edit" | "done";
}

type Show = Dispatch<SetStateAction<OpenAssessment | null>>;
type Sessions = NonNullable<Assessment["sessions"]>;

/** « Révisé 1 sur 4 », sur la ligne d'un examen ; rien s'il ne reste aucune séance prévue. */
export const revised = ({ done, total }: Sessions) =>
  done < total ? `Révisé ${String(done)} sur ${String(total)}` : undefined;

/** Ses révisions, en une phrase : ce qui est fait, puis quand vient la suite. */
function revisions({ done, total, next_on }: Sessions, dueOn: string | null, daysLeft: number | null): string {
  const times = `Révisé ${String(done)} fois`;
  if (done === total) return `${times}.`;
  const rest = `${times} sur ${String(total)}`;
  if (next_on === null || dueOn === null || daysLeft === null) return `${rest}.`;
  return `${rest}, la suite ${relativeDay(daysLeft - daysBetween(next_on, dueOn))}.`;
}

/** Un devoir ou un examen touché : ce qu'on en sait, puis finir, modifier ou supprimer. Terminé, il se rouvre. */
export function AssessmentSheet({
  shown,
  onShow,
}: {
  shown: OpenAssessment | null;
  onShow: Show;
}) {
  const close = () => {
    onShow(null);
  };
  return (
    <SheetFor value={shown} onClose={close}>
      {({ item, step }) => {
        if (step === "about") return <About item={item} onShow={onShow} />;
        if (step === "date") return <GiveDate item={item} onShow={onShow} />;
        if (step === "edit") return <Edit item={item} onDone={close} />;
        if (step === "done") {
          return (
            <ReopenSheet
              title={item.title}
              about={`${item.course_name === null ? "" : `${item.course_name}. `}Terminé ${longDate(localDay(item.completed_at ?? ""))}.`}
              onReopen={() => reopenAssessment(item.id)}
              onDone={close}
            />
          );
        }
        const session = item.sessions?.next_id;
        if (step === "session" && session) {
          return (
            <FinishSheet
              title={`Réviser ${item.title}`}
              steps={0}
              onFinish={(minutes) => completeTask(session, minutes)}
              onUndo={() => reopenTask(session)}
              onDone={close}
            />
          );
        }
        return (
          <FinishSheet
            title={item.title}
            {...(item.sessions && { steps: item.sessions.total - item.sessions.done })}
            onFinish={(minutes) => completeAssessment(item.id, minutes)}
            onUndo={() => reopenAssessment(item.id)}
            onDone={close}
          />
        );
      }}
    </SheetFor>
  );
}

/** Noté sans date (D-AP) : un appui sur le jour l'enregistre. Le reste est derrière « Autre chose ». */
function GiveDate({ item, onShow }: { item: Assessment; onShow: (next: OpenAssessment | null) => void }) {
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (due_on: string) =>
      updateAssessment(item.id, {
        course_id: item.course_id,
        kind: item.kind,
        title: item.title,
        due_on,
        weight: item.weight,
        estimate_minutes: item.estimate_minutes,
      }),
    onSuccess: async () => {
      onShow(null);
      await Promise.all(["academic", "planning"].map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    },
  });
  return (
    <Sheet title="Pour quand ?">
      <p className="mt-1.5 text-ink-muted [overflow-wrap:anywhere]">
        {[item.title, item.course_name].filter(Boolean).join(" · ")}
      </p>
      <DayPicker
        value={null}
        disabled={save.isPending}
        onPick={(iso) => {
          save.mutate(iso);
        }}
      />
      {save.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {save.error instanceof AcademicRefusedError ? save.error.message : "Ça n'a pas marché. Réessaie."}
        </p>
      )}
      <Button
        variant="quiet"
        className="mt-2 w-full"
        onClick={() => {
          onShow({ item, step: "about" });
        }}
      >
        Autre chose
      </Button>
    </Sheet>
  );
}

function About({ item, onShow }: { item: Assessment; onShow: Show }) {
  const queryClient = useQueryClient();
  const [removing, setRemoving] = useState(false);
  const sessions = item.sessions?.total ? item.sessions : null;
  // Avant le jour de l'examen, ce qu'on termine, c'est une séance ; son rond, lui, termine l'examen.
  const revising = item.days_left !== null && item.days_left > 0 && sessions?.next_id != null;
  const plan = useMutation({
    mutationFn: (planned: boolean) => planSessions(item.id, planned),
    onSuccess: async (changed) => {
      // Fermée entre-temps, ou ouverte sur un autre : elle ne se rouvre pas.
      onShow((now) => (now?.item.id === item.id ? { item: changed, step: now.step } : now));
      await Promise.all(["academic", "planning"].map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    },
  });
  const facts = [
    item.kind === "exam" && "Examen",
    item.course_name,
    !sessions && item.estimate_minutes !== null && duration(item.estimate_minutes),
    item.weight !== null && `coefficient ${weight(item.weight)}`,
  ].filter(Boolean);
  return (
    <Sheet title={item.title}>
      {facts.length > 0 && <p className="mt-1.5 text-ink-muted [overflow-wrap:anywhere]">{facts.join(" · ")}</p>}
      <p className={cn("mt-1", item.overdue ? "text-danger" : "text-ink-muted")}>
        {item.due_on === null || item.days_left === null
          ? "Date à préciser."
          : `${item.overdue ? "En retard : pour" : "Pour"} ${longDate(item.due_on)} (${relativeDay(item.days_left)}).`}
      </p>
      {sessions && <p className="mt-1 text-ink-muted">{revisions(sessions, item.due_on, item.days_left)}</p>}
      <Button
        className="mt-5 w-full"
        onClick={() => {
          onShow({ item, step: revising ? "session" : "finish" });
        }}
      >
        {revising ? "J'ai fait une séance" : "J'ai fini"}
      </Button>
      <Button
        variant="secondary"
        className="mt-2.5 w-full"
        onClick={() => {
          onShow({ item, step: "edit" });
        }}
      >
        Modifier
      </Button>
      {(item.sessions?.removable || item.sessions?.can_plan) && (
        <Button
          variant="secondary"
          className="mt-2.5 w-full"
          disabled={plan.isPending}
          onClick={() => {
            plan.mutate(!item.sessions?.removable);
          }}
        >
          {item.sessions.removable ? "Retirer les révisions" : "Remettre les révisions"}
        </Button>
      )}
      {plan.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {plan.error instanceof AcademicRefusedError ? plan.error.message : "Ça n'a pas marché. Réessaie."}
        </p>
      )}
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
        title={`Supprimer « ${item.title} » ?`}
        description="Sa tâche disparaît aussi de ta liste."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await removeAssessment(item.id);
          onShow(null);
          void queryClient.invalidateQueries({ queryKey: ["academic"] });
        }}
      />
    </Sheet>
  );
}

function Edit({ item, onDone }: { item: Assessment; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<AssessmentKind>(item.kind);
  const [title, setTitle] = useState(item.title);
  const [dueOn, setDueOn] = useState(item.due_on);
  const [dating, setDating] = useState(false);
  const [course, setCourse] = useState(item.course_id);
  const [choosing, setChoosing] = useState(false);
  const courses = useQuery(coursesQuery).data;
  const courseName = courses?.find(({ id }) => id === course)?.name ?? (course === item.course_id ? item.course_name : null);
  const [hours, setHours] = useState(minutesToHours(item.estimate_minutes));
  // Il a retiré des séances : leur nombre ne suit plus la durée, ne le promets pas.
  const fixed = !!item.sessions?.total && !item.sessions.follows;
  const [unclear, setUnclear] = useState(false);
  const hoursField = useRef<HTMLInputElement>(null);
  const [coefficient, setCoefficient] = useState(item.weight === null ? "" : weight(item.weight));
  const save = useMutation({
    mutationFn: async (estimate: number | null) => {
      const value = coefficient.trim() === "" ? null : Number(coefficient.replace(",", "."));
      if (value !== null && !(value > 0 && value <= 100)) {
        throw new AcademicRefusedError("Le coefficient doit être plus grand que 0, et de 100 au plus.");
      }
      await updateAssessment(item.id, {
        course_id: course,
        kind,
        title, // nettoyé par le serveur (une ligne, sans caractère invisible)
        due_on: dueOn,
        weight: value,
        estimate_minutes: estimate,
      });
    },
    onSuccess: async () => {
      onDone();
      await queryClient.invalidateQueries({ queryKey: ["academic"] });
    },
  });
  return (
    <Sheet title="Modifier">
      <form
        aria-label={`Modifier « ${item.title} »`}
        className="mt-4 flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          const estimate = hoursToMinutes(hours);
          if (estimate === undefined) {
            setUnclear(true);
            hoursField.current?.focus();
          } else save.mutate(estimate);
        }}
      >
        <Field label="Titre">
          {(id) => (
            <Input
              id={id}
              value={title}
              maxLength={110}
              required
              autoComplete="off"
              onChange={(e) => {
                setTitle(e.target.value);
              }}
            />
          )}
        </Field>
        <KindChoice kind={kind} onChange={setKind} />
        <Choices>
          <Choice
            label="Pour"
            value={dueOn === null ? null : longDate(dueOn)}
            onPress={() => {
              setDating(true);
            }}
          />
          <Choice
            label="Cours"
            value={courseName ?? "Aucun"}
            onPress={() => {
              setChoosing(true);
            }}
          />
        </Choices>
        <DateSheet
          open={dating}
          value={dueOn}
          past
          onOpenChange={setDating}
          onPick={(iso) => {
            setDueOn(iso);
            setDating(false);
          }}
          onClear={() => {
            setDueOn(null);
            setDating(false);
          }}
        />
        <CourseSheet
          open={choosing}
          value={course}
          onOpenChange={setChoosing}
          onPick={(id) => {
            setCourse(id);
            setChoosing(false);
          }}
        />
        <div className="grid grid-cols-2 gap-3">
          <Field label={kind === "exam" && !fixed ? "Révisions, en heures" : "Durée, en heures"} error={unclear && "Écris par exemple 1,5 ou 1 h 30 ou 45 min."}>
            {(id, described) => (
              <Input
                id={id}
                inputMode="decimal"
                {...described}
                ref={hoursField}
                value={hours}
                autoComplete="off"
                placeholder="1,5"
                enterKeyHint="next"
                onChange={(e) => {
                  setHours(e.target.value);
                  setUnclear(false);
                }}
              />
            )}
          </Field>
          <Field label="Coefficient">
            {(id) => (
              <Input
                id={id}
                inputMode="decimal"
                value={coefficient}
                autoComplete="off"
                placeholder="1"
                onChange={(e) => {
                  setCoefficient(e.target.value);
                }}
              />
            )}
          </Field>
        </div>
        {save.isError && (
          <p role="alert" className="text-sm text-danger">
            {save.error instanceof AcademicRefusedError ? save.error.message : "Ça n'a pas marché. Réessaie."}
          </p>
        )}
        <Button type="submit" className="mt-1 w-full" disabled={save.isPending || !title.trim()}>
          Enregistrer
        </Button>
      </form>
    </Sheet>
  );
}

/** Devoir ou examen, les deux visibles. */
function KindChoice({ kind, onChange }: { kind: AssessmentKind; onChange: (kind: AssessmentKind) => void }) {
  return (
    <div role="group" aria-label="Type" className="grid grid-cols-2 gap-2">
      {(["assignment", "exam"] as const).map((key) => (
        <Chip
          key={key}
          pressed={key === kind}
          className="rounded-[0.875rem]"
          onPress={() => {
            onChange(key);
          }}
        >
          {key === "exam" ? "Examen" : "Devoir"}
        </Chip>
      ))}
    </div>
  );
}
