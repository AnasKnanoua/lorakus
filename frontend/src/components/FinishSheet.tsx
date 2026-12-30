import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { failureText } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Sheet } from "@/components/ui/sheet";
import { duration } from "@/lib/format";
import { useFinished } from "@/lib/useFinished";

/** Temps passé proposé quand on termine ; aucun choix : « Je ne sais pas ». */
const SPENT = [30, 60, 90, 120, 180] as const;

/** Terminer une tâche termine aussi ses étapes : le dire avant. */
function withSteps(open: number | undefined): string {
  if (open === undefined) return "Ses étapes aussi, s'il en reste. ";
  if (open === 0) return "";
  return open === 1 ? "L'étape qui reste aussi. " : `Les ${String(open)} étapes qui restent aussi. `;
}

/**
 * « Terminer ? », la même question pour une tâche, un devoir ou une étape de projet : elle est là pour
 * le temps passé, pas pour confirmer ; « Annuler » suit (D-AH). À poser dans un `Dialog.Root`.
 */
export function FinishSheet({
  title,
  steps,
  onFinish,
  onUndo,
  onDone,
}: {
  title: string;
  /** Étapes encore ouvertes, terminées avec elle ; absent quand la page ne le sait pas. */
  steps?: number;
  /** `minutes` : le temps passé, nul s'il n'est pas dit. */
  onFinish: (minutes: number | null) => Promise<unknown>;
  /** L'inverse, pour « Annuler ». */
  onUndo: () => Promise<unknown>;
  onDone: () => void;
}) {
  const [spent, setSpent] = useState<number | null>(null);
  const finished = useFinished();
  const finish = useMutation({
    mutationFn: () => onFinish(spent),
    onSuccess: async () => {
      onDone();
      await finished({ title, undo: onUndo });
    },
  });
  return (
    <Sheet
      title={`Terminer « ${title} » ?`}
      description={`${withSteps(steps)}Ça t'a pris combien de temps ?`}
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
          {failureText(finish.error)}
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
