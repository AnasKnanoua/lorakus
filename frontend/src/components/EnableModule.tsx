import { useMutation, useQueryClient } from "@tanstack/react-query";

import { enableModule } from "@/api/modules";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/list";

/** À la place d'une page dont le module n'est pas encore activé : un seul geste, une seule fois. */
export function EnableModule({ id, title, help }: { id: string; title: string; help: string }) {
  const queryClient = useQueryClient();
  const enable = useMutation({
    mutationFn: () => enableModule(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [id] }),
  });
  return (
    <Card>
      <h2 className="text-lg font-bold">{title}</h2>
      <p className="mt-1 text-ink-muted">Une seule fois. {help}</p>
      <Button
        className="mt-4 w-full"
        disabled={enable.isPending}
        onClick={() => {
          enable.mutate();
        }}
      >
        Activer
      </Button>
      {enable.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          L'activation a échoué. Réessaie dans un instant.
        </p>
      )}
    </Card>
  );
}
