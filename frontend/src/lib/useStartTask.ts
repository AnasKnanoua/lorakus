import { useMutation, useQueryClient } from "@tanstack/react-query";

import { answerReminder } from "@/api/notifications";
import { startTask, type NextTask } from "@/api/planning";
import { nextQuery } from "@/lib/queries";

/**
 * « Je commence » : fait taire le rappel de la tâche ; sans rappel, le serveur note seulement
 * qu'elle est commencée, pour ne rien proposer d'autre pendant ce temps (D-AK). La liste est relue
 * d'abord : le rappel a pu naître pendant que l'écran restait ouvert. Rend vrai si un rappel
 * s'est tu.
 */
export function useStartTask(task: NextTask) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const now = await queryClient.query({ ...nextQuery, staleTime: 0, retry: false });
      const signal = (now.find((t) => t.id === task.id) ?? task).signal_id;
      if (signal === null) await startTask(task.id);
      else await answerReminder(signal, "started");
      return signal !== null;
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["notifications"] }),
  });
}
