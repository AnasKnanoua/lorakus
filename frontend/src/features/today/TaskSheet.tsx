import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { completeTask, reopenTask, type PlannedTask } from "@/api/planning";
import { FinishSheet } from "@/components/FinishSheet";
import { Button, buttonVariants } from "@/components/ui/button";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { cn } from "@/lib/cn";
import { duration, longDate, relativeDay } from "@/lib/format";
import { NAV_ITEMS } from "@/navigation";

import { names } from "./moments";

export interface OpenTask {
  task: PlannedTask;
  /** Ouverte par son rond : la question de fin tout de suite. */
  finishing: boolean;
}

/** Une tâche touchée dans Ma journée : ce qu'on en sait, puis « J'ai fini ». */
export function TaskSheet({ open, onClose }: { open: OpenTask | null; onClose: () => void }) {
  return (
    <SheetFor value={open} onClose={onClose}>
      {(shown) => <TaskContent {...shown} onClose={onClose} />}
    </SheetFor>
  );
}

function TaskContent({ task, finishing, onClose }: OpenTask & { onClose: () => void }) {
  const [asked, setAsked] = useState(finishing);
  const { title, from, rank } = names(task);
  const page = NAV_ITEMS.find((item) => item.id === task.module);

  if (asked) {
    return (
      <FinishSheet
        title={title}
        steps={task.open_steps}
        onFinish={(minutes) => completeTask(task.id, minutes)}
        onUndo={() => reopenTask(task.id)}
        onDone={onClose}
      />
    );
  }
  const due = task.due_on !== null && task.days_left !== null;
  return (
    <Sheet title={title}>
      <p className="mt-1.5 text-ink-muted">
        {from && `${from}. `}
        {rank && `Séance ${rank}. `}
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
