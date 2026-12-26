import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { completeTask, type PlannedTask } from "@/api/planning";
import { Button, buttonVariants } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Sheet } from "@/components/ui/sheet";
import { cn } from "@/lib/cn";
import { duration, longDate, relativeDay } from "@/lib/format";
import { NAV_ITEMS } from "@/navigation";

import { names } from "./moments";

/** Temps passé proposé quand on termine ; aucun choix : « sans préciser ». */
const SPENT = [30, 60, 90, 120, 180] as const;

export interface OpenTask {
  task: PlannedTask;
  /** Ouverte par son rond : la question de fin tout de suite. */
  finishing: boolean;
}

/** Une tâche touchée dans Ma journée : ce qu'on en sait, puis « J'ai fini ». */
export function TaskSheet({ open, onClose }: { open: OpenTask | null; onClose: () => void }) {
  return (
    <Dialog.Root
      open={open !== null}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      {open && <TaskContent key={open.task.id} {...open} onClose={onClose} />}
    </Dialog.Root>
  );
}

/** Terminer une tâche termine aussi ses étapes : le dire avant. */
function withSteps(open: number): string {
  if (open === 0) return "";
  return open === 1 ? ", avec l'étape qui reste" : `, avec les ${String(open)} étapes qui restent`;
}

function TaskContent({ task, finishing, onClose }: OpenTask & { onClose: () => void }) {
  const [asked, setAsked] = useState(finishing);
  const [spent, setSpent] = useState<number | null>(null);
  const queryClient = useQueryClient();
  const finish = useMutation({
    mutationFn: () => completeTask(task.id, spent),
    onSuccess: async () => {
      onClose();
      // Le devoir ou l'étape de projet suit dans son module, quelques secondes plus tard.
      await Promise.all(
        ["planning", "notifications", "academic", "projects"].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
  });
  const { title, from } = names(task);
  const page = NAV_ITEMS.find((item) => item.id === task.module);

  if (asked) {
    return (
      <Sheet
        title={`Terminer « ${title} » ?`}
        description={`Pour de bon${withSteps(task.open_steps)}. Ça t'a pris combien de temps ?`}
      >
        <div role="group" aria-label="Temps passé" className="mt-5 grid grid-cols-3 gap-2">
          {[...SPENT, null].map((minutes) => (
            <Chip
              key={minutes ?? "none"}
              pressed={spent === minutes}
              className="px-1 text-sm whitespace-nowrap"
              onPress={() => {
                setSpent(minutes);
              }}
            >
              {minutes === null ? "Je ne sais pas" : duration(minutes)}
            </Chip>
          ))}
        </div>
        {finish.isError && (
          <p role="alert" className="mt-3 text-sm text-danger">
            Ça n'a pas marché. Réessaie.
          </p>
        )}
        <Button
          className="mt-5 w-full"
          disabled={finish.isPending}
          onClick={() => {
            finish.mutate();
          }}
        >
          Terminer
        </Button>
      </Sheet>
    );
  }
  const due = task.due_on !== null && task.days_left !== null;
  return (
    <Sheet title={title}>
      <p className="mt-1.5 text-ink-muted">
        {from && `${from}. `}
        {task.estimate_minutes === null
          ? "Durée inconnue : Lorakus compte 1 h. Dis-lui si c'est plus long ou plus court."
          : `Environ ${duration(task.estimate_minutes)}.`}
      </p>
      {due && (
        <p className={cn("mt-1", task.overdue ? "text-danger" : "text-ink-muted")}>
          {task.overdue ? "En retard : pour" : "Pour"} {longDate(task.due_on ?? "")} (
          {relativeDay(task.days_left ?? 0)}).
        </p>
      )}
      <div className="mt-5 flex flex-col gap-2.5">
        <Button
          onClick={() => {
            setAsked(true);
          }}
        >
          J'ai fini
        </Button>
        {page && (
          <Link to={page.to} className={buttonVariants({ variant: "secondary" })}>
            Ouvrir {page.label}
          </Link>
        )}
      </div>
    </Sheet>
  );
}
