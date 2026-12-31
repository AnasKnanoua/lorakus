import { useQueryClient } from "@tanstack/react-query";

import { useNotice } from "@/components/Notice";

/** La tâche, le devoir et l'étape se suivent d'une page à l'autre, à quelques secondes près. */
export function useRefreshTasks() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all(
      ["planning", "notifications", "academic", "projects"].map((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      ),
    );
}

/**
 * À appeler dès que quelque chose est terminé : le dit, propose « Annuler » (D-AH), et relit les
 * listes. Rien ne dépend de l'écran d'où vient le geste : il peut avoir disparu.
 */
export function useFinished() {
  const say = useNotice();
  const refresh = useRefreshTasks();
  return (what: { title: string; along?: string; undo: () => Promise<unknown>; undone?: string; onUndone?: () => void }) => {
    say({
      // Un nom long se coupe à la fin : ce qui s'est terminé avec passe devant.
      text: `Terminé${what.along ?? ""} : ${what.title}`,
      ...(what.undone && { undone: what.undone }),
      undo: async () => {
        try {
          await what.undo();
        } finally {
          await refresh(); // refusé aussi : ce qui s'affiche n'est plus à jour
        }
        what.onUndone?.();
      },
    });
    return refresh();
  };
}
