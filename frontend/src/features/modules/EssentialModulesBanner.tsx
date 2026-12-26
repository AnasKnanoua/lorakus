import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { enableModule, type ModuleState } from "@/api/modules";
import { Button } from "@/components/ui/button";
import { modulesQuery } from "@/lib/queries";

/**
 * Avertit quand un module indispensable est desactive (PR 59), sur toutes les pages.
 *
 * Recette du 2026-12-13 : le Sergent n'avait aucun bouton d'activation et aucun rappel n'est
 * parti en trois semaines. Le bandeau ne se ferme pas : il reste tant que le module est
 * desactive, avec ce qu'on perd (dit par le module) et un bouton pour le reactiver.
 */
export function EssentialModulesBanner() {
  const modules = useQuery(modulesQuery);
  const missing = (modules.data ?? []).filter((m) => m.essential !== null && !m.enabled);
  if (missing.length === 0) {
    return null;
  }
  return (
    <>
      {missing.map((module) => (
        <MissingModule key={module.id} module={module} />
      ))}
    </>
  );
}

function MissingModule({ module }: { module: ModuleState }) {
  const queryClient = useQueryClient();
  const enable = useMutation({
    mutationFn: () => enableModule(module.id),
    onSuccess: async () => {
      // Un module de plus change d'autres ecrans (Ma journee, briefing) : tout est relu.
      await queryClient.invalidateQueries();
    },
  });

  return (
    <section
      role="alert"
      aria-label={`${module.name} désactivé`}
      className="mx-auto mt-2 mb-1 flex w-[min(100%-2rem,42rem)] flex-wrap items-center gap-x-3 gap-y-2 rounded-card bg-notice-soft px-4 py-2.5 text-sm text-notice"
    >
      <p className="min-w-0 flex-1">
        <strong className="font-medium">{module.name} : module désactivé.</strong> {module.essential}
        {enable.isError && " L'activation a échoué, réessaie."}
      </p>
      <Button
        size="sm"
        disabled={enable.isPending}
        onClick={() => {
          enable.mutate();
        }}
      >
        Activer
      </Button>
    </section>
  );
}
