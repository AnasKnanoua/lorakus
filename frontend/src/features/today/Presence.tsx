import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { declarePresence, type Presence as PresenceState } from "@/api/account";
import { Button } from "@/components/ui/button";
import { presenceQuery } from "@/lib/queries";

/** Ce que Lorakus croit, en clair (ADR 0044) : rien ne dépend de l'heure de la journée. */
export const PRESENCE_TEXT: Record<PresenceState["state"], string> = {
  awake: "Lorakus te croit réveillé : un rappel peut te notifier.",
  asleep: "Tu dors : pas de notification, sauf urgence critique.",
  silent: "Sans nouvelles de toi depuis plus de 3 heures : pas de notification, sauf urgence critique.",
};

/**
 * Éveil estimé et déclaration (PR 60, ADR 0044). Aucune plage de travail à donner : Lorakus
 * regarde ton activité récente ; « Je vais dormir » et « Je suis debout » le corrigent.
 */
export function Presence() {
  const presence = useQuery(presenceQuery);
  const queryClient = useQueryClient();
  const declare = useMutation({
    mutationFn: declarePresence,
    onSuccess: (data) => {
      queryClient.setQueryData(presenceQuery.queryKey, data);
    },
  });
  if (!presence.data) {
    return null;
  }
  const asleep = presence.data.state === "asleep";
  return (
    <section aria-label="Éveil" className="mb-6 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm text-ink-faint">
      <p className="min-w-0 flex-1">
        {PRESENCE_TEXT[presence.data.state]}
        {declare.isError && " Le changement a échoué, réessaie."}
      </p>
      <Button
        size="sm"
        variant="quiet"
        disabled={declare.isPending}
        onClick={() => {
          declare.mutate(asleep ? "awake" : "asleep");
        }}
      >
        {asleep ? "Je suis debout" : "Je vais dormir"}
      </Button>
    </section>
  );
}
