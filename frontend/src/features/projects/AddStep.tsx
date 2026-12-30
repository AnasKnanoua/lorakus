import * as Dialog from "@radix-ui/react-dialog";
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { addProjectTask, type Project, type StepDraft } from "@/api/projects";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";

import { Alert, useRefresh } from "./shared";
import { StepForm } from "./StepForm";

const EMPTY: StepDraft = { title: "", due_on: null, estimate_minutes: null };

/**
 * Une étape : une phrase suffit. La date et la durée sont facultatives, et se corrigent ensuite. La
 * feuille reste ouverte pour en écrire plusieurs.
 */
export function AddStep({
  project,
  open,
  onOpenChange,
}: {
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const refresh = useRefresh();
  const field = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(EMPTY);
  const [added, setAdded] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => addProjectTask(project.id, draft),
    onSuccess: async () => {
      setAdded(draft.title.trim());
      setDraft(EMPTY);
      field.current?.focus();
      await refresh();
    },
  });
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        setAdded(null);
        onOpenChange(next);
      }}
    >
      <Sheet title="Ajouter une étape" keeps>
        <StepForm
          label="Ajouter une étape"
          field={field}
          draft={draft}
          focus
          onChange={(next) => {
            if (next.title !== draft.title) setAdded(null);
            setDraft(next);
          }}
          onSubmit={() => {
            add.mutate();
          }}
        >
          <Alert error={add.error} />
          <p role="status" className="min-h-5 text-sm text-ink-muted [overflow-wrap:anywhere]">
            {added !== null && `« ${added} » est ajoutée. Une autre ?`}
          </p>
          <Button type="submit" className="w-full" disabled={add.isPending || !draft.title.trim()}>
            Ajouter
          </Button>
        </StepForm>
      </Sheet>
    </Dialog.Root>
  );
}
