import * as Dialog from "@radix-ui/react-dialog";
import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";

/**
 * Confirmation d'une action qu'on ne peut pas defaire (Radix Dialog : focus piege, Echap,
 * annonce). Destructive par defaut (bouton rouge) ; `tone="plain"` pour une action definitive
 * qui ne detruit rien, comme effacer ses horaires du jour. `children` : un champ facultatif sous le texte
 * (le temps passe sur un devoir, PR 49).
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  onConfirm,
  tone = "danger",
  failure = "La suppression a échoué. Réessaie.",
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel: string;
  onConfirm: () => Promise<void>;
  tone?: "danger" | "plain";
  /** Message affiche si `onConfirm` echoue. */
  failure?: string;
  children?: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  // Le titre nomme souvent la chose supprimée, oubliée dès la réponse : il reste le temps de la sortie.
  const [asked, setAsked] = useState(title);
  if (open && asked !== title) setAsked(title);
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      {/* Confirmation definitive, annoncee comme une alerte qui attend une reponse. */}
      <Sheet alert title={asked} description={description}>
        {children}
        {failed && (
          <p role="alert" className="mt-3 text-sm text-danger">
            {failure}
          </p>
        )}
        <div className="mt-6 grid grid-cols-2 gap-2.5">
          <Dialog.Close asChild>
            <Button variant="secondary">Annuler</Button>
          </Dialog.Close>
          <Button
            variant={tone === "danger" ? "danger" : "primary"}
            disabled={busy}
            onClick={() => {
              setBusy(true);
              setFailed(false);
              onConfirm()
                .then(() => {
                  onOpenChange(false);
                })
                .catch(() => {
                  setFailed(true);
                })
                .finally(() => {
                  setBusy(false);
                });
            }}
          >
            {confirmLabel}
          </Button>
        </div>
      </Sheet>
    </Dialog.Root>
  );
}
