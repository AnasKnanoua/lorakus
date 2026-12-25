import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, type ReactNode } from "react";

import { completeTask } from "@/api/planning";
import { Button, buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { duration } from "@/lib/format";

// Écran pour le pouce : l'action principale fait 56 px de haut, les autres 48 ou 44.
export const MAIN = "h-14 w-full rounded-2xl text-md";
export const SIDE = "h-12 flex-1 rounded-2xl";
export const SMALL = "h-11 px-3";

/** Temps passé proposé quand on termine ; au-delà, « Sans préciser ». */
const SPENT = [30, 60, 90, 120, 180] as const;

/**
 * « J'ai fini » : terminer ne se défait pas, donc rien n'est envoyé avant cette seconde réponse,
 * le temps passé, qui sert de confirmation.
 */
export function Finishing({
  task,
  onBack,
  onFinished,
  onFailed,
}: {
  task: { id: string; title: string; open_steps: number };
  onBack: () => void;
  onFinished: () => void;
  /** Une promesse rendue ici est attendue avant d'afficher l'échec. */
  onFailed: (error: Error) => unknown;
}) {
  const queryClient = useQueryClient();
  const finish = useMutation({
    mutationFn: (minutes: number | null) => completeTask(task.id, minutes),
    onSuccess: async () => {
      onFinished();
      // Le devoir ou l'étape de projet suit dans son module, quelques secondes plus tard.
      await Promise.all(
        ["planning", "notifications", "academic", "projects"].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
    onError: onFailed,
  });
  return (
    <Panel title={`Terminer « ${task.title} » ?`} moved>
      <p className="text-md text-ink-muted">
        Ça t'a pris combien de temps ? Ta réponse termine la tâche pour de bon
        {task.open_steps > 0 && `, avec ${steps(task.open_steps)}`}.
      </p>
      <div role="group" aria-label="Temps passé" className="grid grid-cols-3 gap-2">
        {[...SPENT, null].map((minutes) => (
          <Button
            key={minutes ?? "none"}
            variant="secondary"
            className="h-12 rounded-2xl px-2"
            disabled={finish.isPending}
            onClick={() => {
              finish.mutate(minutes);
            }}
          >
            {minutes === null ? "Sans préciser" : duration(minutes)}
          </Button>
        ))}
      </div>
      <Button variant="quiet" className={SMALL} disabled={finish.isPending} onClick={onBack}>
        Pas encore fini
      </Button>
      {finish.isError && <Failure />}
    </Panel>
  );
}

function steps(count: number): string {
  return count === 1 ? "sa dernière étape" : `ses ${String(count)} étapes restantes`;
}

export function Failure() {
  return (
    <p role="alert" className="text-sm text-danger">
      Le serveur n'a pas confirmé ta réponse. Réessaie.
    </p>
  );
}

export function DayLink() {
  return (
    <Link to="/today" className={cn(buttonVariants({ variant: "quiet", size: "sm" }), SMALL)}>
      Voir ma journée
    </Link>
  );
}

/**
 * Titre puis contenu. `moved` : on y arrive en touchant un bouton qui vient de disparaître ; le
 * focus va au titre, sinon un lecteur d'écran se retrouve en haut de page sans rien entendre.
 */
export function Panel({
  title,
  lead,
  moved = false,
  children,
}: {
  title: string;
  lead?: string;
  moved?: boolean;
  children?: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (moved) heading.current?.focus();
  }, [moved, title]);
  return (
    <div className={cn("flex flex-col gap-5", moved && "animate-fade-up")}>
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-semibold text-balance outline-none [overflow-wrap:anywhere]">
        {lead && (
          <>
            <span className="mb-1 block text-md font-medium tracking-normal text-accent">{lead}</span>{" "}
          </>
        )}
        {title}
      </h1>
      {children}
    </div>
  );
}

/** Plus rien à répondre : une phrase, et la sortie. */
export function Message({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Panel title={title} moved>
      {children && <p className="text-md text-ink-muted [overflow-wrap:anywhere]">{children}</p>}
      <Link to="/today" className={cn(buttonVariants({ variant: "secondary" }), MAIN)}>
        Voir ma journée
      </Link>
    </Panel>
  );
}
