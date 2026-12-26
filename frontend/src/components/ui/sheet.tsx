import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";

/**
 * La feuille qui monte du bas (fenêtre au centre sur ordinateur), à poser dans un `Dialog.Root`
 * de Radix : focus piégé, Échap, annonce. Pas de poignée dessinée : on ne la tire pas.
 * `alert` : une question qui attend une réponse ; elle n'a pas de croix, ses boutons suffisent.
 */
export function Sheet({
  title,
  hideTitle = false,
  description,
  alert = false,
  children,
}: {
  title: string;
  /** Le titre est lu, pas affiché : le contenu dit déjà de quoi il s'agit. */
  hideTitle?: boolean;
  description?: ReactNode;
  alert?: boolean;
  children: ReactNode;
}) {
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="scrim fixed inset-0 z-40 bg-[var(--scrim)]" />
      <Dialog.Content
        role={alert ? "alertdialog" : "dialog"}
        {...(description ? {} : { "aria-describedby": undefined })}
        className="sheet fixed inset-x-0 bottom-0 z-50 mx-auto max-h-[92dvh] max-w-lg overflow-y-auto overscroll-contain rounded-t-sheet bg-raised px-5 pt-6 pb-[max(1.25rem,env(safe-area-inset-bottom))] sm:top-[15%] sm:bottom-auto sm:max-h-[75dvh] sm:rounded-sheet sm:shadow-float"
      >
        <div className="flex items-start gap-2">
          <Dialog.Title
            className={cn(
              "min-w-0 flex-1 text-xl font-bold text-balance [overflow-wrap:anywhere]",
              hideTitle && "sr-only",
            )}
          >
            {title}
          </Dialog.Title>
          {!alert && (
            <Dialog.Close asChild>
              <Button variant="quiet" size="icon" aria-label="Fermer" className="-mt-2.5 -mr-2.5 ml-auto">
                <X aria-hidden="true" />
              </Button>
            </Dialog.Close>
          )}
        </div>
        {description && <Dialog.Description className="mt-1.5 text-ink-muted">{description}</Dialog.Description>}
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  );
}
