import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type ReactNode } from "react";

import {
  AcademicRefusedError,
  completeAssessment,
  removeAssessment,
  updateAssessment,
  type Assessment,
  type AssessmentKind,
} from "@/api/academic";
import { DateSheet } from "@/components/DateSheet";
import { FinishSheet } from "@/components/FinishSheet";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Choice, Choices } from "@/components/ui/choice";
import { Input } from "@/components/ui/input";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { cn } from "@/lib/cn";
import { duration, hoursToMinutes, longDate, minutesToHours, relativeDay, weight } from "@/lib/format";

export interface OpenAssessment {
  item: Assessment;
  step: "about" | "finish" | "edit";
}

/** Un devoir ou un examen touché : ce qu'on en sait, puis finir, modifier ou supprimer. */
export function AssessmentSheet({
  shown,
  onShow,
}: {
  shown: OpenAssessment | null;
  onShow: (next: OpenAssessment | null) => void;
}) {
  const close = () => {
    onShow(null);
  };
  return (
    <SheetFor value={shown} onClose={close}>
      {({ item, step }) => {
        if (step === "about") return <About item={item} onShow={onShow} />;
        if (step === "edit") return <Edit item={item} onDone={close} />;
        return (
          <FinishSheet
            title={item.title}
            onFinish={(minutes) => completeAssessment(item.id, minutes)}
            onDone={close}
          />
        );
      }}
    </SheetFor>
  );
}

function About({ item, onShow }: { item: Assessment; onShow: (next: OpenAssessment | null) => void }) {
  const queryClient = useQueryClient();
  const [removing, setRemoving] = useState(false);
  const facts = [
    item.kind === "exam" && "Examen",
    item.course_name,
    item.estimate_minutes !== null && duration(item.estimate_minutes),
    item.weight !== null && `coefficient ${weight(item.weight)}`,
  ];
  return (
    <Sheet title={item.title}>
      <p className="mt-1.5 text-ink-muted [overflow-wrap:anywhere]">{facts.filter(Boolean).join(" · ")}</p>
      <p className={cn("mt-1", item.overdue ? "text-danger" : "text-ink-muted")}>
        {item.overdue ? "En retard : pour" : "Pour"} {longDate(item.due_on)} ({relativeDay(item.days_left)}).
      </p>
      <Button
        className="mt-5 w-full"
        onClick={() => {
          onShow({ item, step: "finish" });
        }}
      >
        J'ai fini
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
  const [hours, setHours] = useState(minutesToHours(item.estimate_minutes));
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
            value={longDate(dueOn)}
            onPress={() => {
              setDating(true);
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
        />
        <div className="grid grid-cols-2 gap-3">
          <Field label="Durée, en heures" error={unclear && "Écris par exemple 1,5 ou 1 h 30 ou 45 min."}>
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

/** Un champ, son nom au-dessus et, s'il est refusé, la raison dessous. */
function Field({
  label,
  error = false,
  children,
}: {
  label: string;
  error?: string | false;
  children: (id: string, described: { "aria-invalid"?: true; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  const errorId = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className="text-sm text-ink-muted">
        {label}
      </label>
      {children(id, error ? { "aria-invalid": true, "aria-describedby": errorId } : {})}
      {error && (
        <p id={errorId} role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
