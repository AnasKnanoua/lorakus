import * as Dialog from "@radix-ui/react-dialog";
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { addProjectTask, type Project } from "@/api/projects";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { duration } from "@/lib/format";

import { Alert, useRefresh } from "./shared";

const LENGTHS = [30, 60, 120, 180] as const;

/**
 * Une étape : une phrase suffit. La date et la durée sont facultatives, mais c'est maintenant ou
 * jamais : le serveur ne modifie pas une étape. La feuille reste ouverte pour en écrire plusieurs.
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
  const [title, setTitle] = useState("");
  const [dueOn, setDueOn] = useState("");
  const [minutes, setMinutes] = useState<number | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => addProjectTask(project.id, { title, due_on: dueOn || null, estimate_minutes: minutes }),
    onSuccess: async () => {
      setAdded(title.trim());
      setTitle("");
      setDueOn("");
      setMinutes(null);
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
        <form
          aria-label="Ajouter une étape"
          className="mt-4 flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Input
            ref={field}
            aria-label="Quelle étape ?"
            placeholder="Quelle étape ?"
            value={title}
            maxLength={110}
            required
            autoFocus
            autoComplete="off"
            onChange={(e) => {
              setAdded(null);
              setTitle(e.target.value);
            }}
          />
          <label className="flex items-center gap-3 text-ink-muted">
            <span className="shrink-0">Pour le</span>
            <Input
              type="date"
              value={dueOn}
              onChange={(e) => {
                setDueOn(e.target.value);
              }}
            />
          </label>
          <div role="group" aria-label="Durée" className="grid grid-cols-4 gap-2">
            {LENGTHS.map((length) => (
              <Chip
                key={length}
                pressed={length === minutes}
                className="px-1"
                onPress={() => {
                  setMinutes(length === minutes ? null : length);
                }}
              >
                {duration(length)}
              </Chip>
            ))}
          </div>
          <Alert error={add.error} />
          <p role="status" className="min-h-5 text-sm text-ink-muted [overflow-wrap:anywhere]">
            {added !== null && `« ${added} » est ajoutée. Une autre ?`}
          </p>
          <Button type="submit" className="w-full" disabled={add.isPending || !title.trim()}>
            Ajouter
          </Button>
        </form>
      </Sheet>
    </Dialog.Root>
  );
}
