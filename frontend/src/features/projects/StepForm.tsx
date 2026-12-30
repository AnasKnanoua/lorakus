import { useMutation } from "@tanstack/react-query";
import { useState, type ReactNode, type Ref } from "react";

import { updateProjectTask, type ProjectTask, type StepDraft } from "@/api/projects";
import { DateSheet } from "@/components/DateSheet";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Choice, Choices } from "@/components/ui/choice";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { cn } from "@/lib/cn";
import { duration, longDate } from "@/lib/format";
import { useRefreshTasks } from "@/lib/useFinished";

import { Alert } from "./shared";

const LENGTHS = [30, 60, 120, 180];

/** Les champs d'une étape, les mêmes pour l'ajouter et la corriger : une phrase, une date, une durée. */
export function StepForm({
  label,
  field,
  draft,
  onChange,
  past = false,
  focus = false,
  onSubmit,
  children,
}: {
  label: string;
  field?: Ref<HTMLInputElement>;
  draft: StepDraft;
  onChange: (next: StepDraft) => void;
  /** Un jour déjà passé reste possible : corriger une étape en retard. */
  past?: boolean;
  focus?: boolean;
  onSubmit: () => void;
  /** L'erreur et le bouton. */
  children: ReactNode;
}) {
  const [dating, setDating] = useState(false);
  // Une durée dite à Lorakus (« 1 h 30 ») n'est pas dans la liste : elle y a sa place, sans se perdre.
  const [own] = useState(draft.estimate_minutes);
  const lengths = own === null || LENGTHS.includes(own) ? LENGTHS : [...LENGTHS, own].sort((a, b) => a - b);
  const date = (due_on: string | null) => {
    onChange({ ...draft, due_on });
    setDating(false);
  };
  return (
    <form
      aria-label={label}
      className="mt-4 flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <Input
        ref={field}
        aria-label="Quelle étape ?"
        placeholder="Quelle étape ?"
        value={draft.title}
        maxLength={110}
        required
        autoFocus={focus}
        autoComplete="off"
        onChange={(e) => {
          onChange({ ...draft, title: e.target.value });
        }}
      />
      <Choices>
        <Choice
          label="Pour"
          value={draft.due_on && longDate(draft.due_on)}
          empty="Sans date"
          onPress={() => {
            setDating(true);
          }}
        />
      </Choices>
      <DateSheet
        open={dating}
        value={draft.due_on}
        past={past}
        onOpenChange={setDating}
        onPick={date}
        onClear={() => {
          date(null);
        }}
      />
      <div role="group" aria-label="Durée" className={cn("grid gap-2", lengths.length > 4 ? "grid-cols-5" : "grid-cols-4")}>
        {lengths.map((length) => (
          <Chip
            key={length}
            pressed={length === draft.estimate_minutes}
            className={cn("px-1 whitespace-nowrap", lengths.length > 4 && "text-sm")}
            onPress={() => {
              onChange({ ...draft, estimate_minutes: length === draft.estimate_minutes ? null : length });
            }}
          >
            {duration(length)}
          </Chip>
        ))}
      </div>
      {children}
    </form>
  );
}

/** Corriger une étape : son titre, sa date, sa durée. Refusée, ce qui est écrit reste. */
export function EditStep({ step, onDone }: { step: ProjectTask; onDone: () => void }) {
  const refresh = useRefreshTasks();
  const { title, due_on, estimate_minutes } = step;
  const [draft, setDraft] = useState<StepDraft>({ title, due_on, estimate_minutes });
  const save = useMutation({
    mutationFn: () => updateProjectTask(step.id, draft),
    onSuccess: async () => {
      onDone();
      await refresh();
    },
  });
  return (
    <Sheet title="Modifier">
      <StepForm
        label={`Modifier « ${step.title} »`}
        draft={draft}
        onChange={setDraft}
        past
        onSubmit={() => {
          save.mutate();
        }}
      >
        <Alert error={save.error} />
        <Button type="submit" className="w-full" disabled={save.isPending || !draft.title.trim()}>
          Enregistrer
        </Button>
      </StepForm>
    </Sheet>
  );
}
