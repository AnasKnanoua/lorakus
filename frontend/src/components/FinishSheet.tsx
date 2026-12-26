import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Sheet } from "@/components/ui/sheet";
import { duration } from "@/lib/format";

/** Temps passé proposé quand on termine ; aucun choix : « Je ne sais pas ». */
const SPENT = [30, 60, 90, 120, 180] as const;

/** Terminer une tâche termine aussi ses étapes : le dire avant. */
function withSteps(open: number | undefined): string {
  if (open === undefined) return ", avec ses étapes s'il en reste";
  if (open === 0) return "";
  return open === 1 ? ", avec l'étape qui reste" : `, avec les ${String(open)} étapes qui restent`;
}

/**
 * « Terminer ? », la même question pour une tâche, un devoir ou une étape de projet : terminer ne se
 * défait pas, donc jamais en un seul appui. À poser dans un `Dialog.Root`.
 */
export function FinishSheet({
  title,
  steps,
  onFinish,
  onDone,
}: {
  title: string;
  /** Étapes encore ouvertes, terminées avec elle ; absent quand la page ne le sait pas. */
  steps?: number;
  /** `minutes` : le temps passé, nul s'il n'est pas dit. */
  onFinish: (minutes: number | null) => Promise<unknown>;
  onDone: () => void;
}) {
  const [spent, setSpent] = useState<number | null>(null);
  const queryClient = useQueryClient();
  const finish = useMutation({
    mutationFn: () => onFinish(spent),
    onSuccess: async () => {
      onDone();
      // La tâche, le devoir et l'étape se suivent d'une page à l'autre, à quelques secondes près.
      await Promise.all(
        ["planning", "notifications", "academic", "projects"].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
  });
  return (
    <Sheet
      title={`Terminer « ${title} » ?`}
      description={`Pour de bon${withSteps(steps)}. Ça t'a pris combien de temps ?`}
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
