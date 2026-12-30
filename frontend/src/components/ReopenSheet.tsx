import { useMutation } from "@tanstack/react-query";

import { failureText } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { useRefreshTasks } from "@/lib/useFinished";

import { useNotice } from "./Notice";

/**
 * Quelque chose de terminé, touché dans sa liste (D-AH) : quand, et de quoi le rouvrir s'il l'était
 * par erreur. À poser dans un `Dialog.Root`.
 */
export function ReopenSheet({
  title,
  about,
  help = "À la fin, Lorakus te redemandera le temps passé.",
  action = "Remettre à faire",
  said = "C'est de nouveau à faire.",
  onReopen,
  onDone,
}: {
  title: string;
  /** Quand c'était terminé. */
  about: string;
  /** Ce que rouvrir change d'autre. */
  help?: string;
  action?: string;
  said?: string;
  onReopen: () => Promise<unknown>;
  onDone: () => void;
}) {
  const say = useNotice();
  const refresh = useRefreshTasks();
  const reopen = useMutation({
    mutationFn: onReopen,
    onSuccess: async () => {
      onDone();
      say({ text: said });
      await refresh();
    },
  });
  return (
    <Sheet title={title} description={about}>
      <p className="mt-1 text-ink-muted">{help}</p>
      {reopen.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {failureText(reopen.error)}
        </p>
      )}
      <Button
        className="mt-5 w-full"
        disabled={reopen.isPending}
        onClick={() => {
          reopen.mutate();
        }}
      >
        {action}
      </Button>
    </Sheet>
  );
}
