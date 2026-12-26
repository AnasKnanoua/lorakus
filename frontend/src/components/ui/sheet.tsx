import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { Fragment, useCallback, useRef, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";

import { pullToClose } from "./pull";

/** La feuille que React vient de détacher, s'il en pose une autre dans le même affichage. */
let detached: HTMLElement | null = null;

/** À la place d'une autre (« J'ai fini », puis « Terminer ? ») : elle est déjà là, elle ne remonte pas. */
function settle(element: HTMLElement) {
  if (!detached || detached.isConnected) return;
  element.style.transition = "none";
  requestAnimationFrame(() => {
    element.style.transition = "";
  });
}

function leave(element: HTMLElement) {
  detached = element;
  queueMicrotask(() => {
    detached = null;
  });
}

/** Sur ordinateur, la fenêtre s'ouvre depuis le bouton touché, qui a encore le focus. */
function openFromTrigger(sheet: HTMLElement) {
  const trigger = document.activeElement;
  if (!trigger || trigger === document.body) return;
  const from = trigger.getBoundingClientRect();
  // Mesures de mise en page : l'échelle de départ fausserait getBoundingClientRect.
  const x = from.left + from.width / 2 - sheet.offsetLeft;
  const y = from.top + from.height / 2 - sheet.offsetTop;
  sheet.style.transformOrigin = `${String(x)}px ${String(y)}px`;
}

/**
 * La feuille qui monte du bas (fenêtre sur ordinateur), à poser dans un `Dialog.Root` de Radix :
 * focus piégé, Échap, annonce. Elle repart par où elle est venue, et se ferme aussi en la tirant
 * vers le bas (pull.ts). `alert` : une question qui attend une réponse ; elle n'a pas de croix, ses
 * boutons suffisent. Le mouvement est dans styles.css.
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
  const scrim = useRef<HTMLDivElement>(null);
  const closer = useRef<HTMLButtonElement>(null);
  const veil = useCallback((element: HTMLDivElement | null) => {
    scrim.current = element;
    if (element) settle(element);
  }, []);
  const frame = useCallback((element: HTMLDivElement | null) => {
    if (!element) return undefined;
    settle(element);
    openFromTrigger(element);
    const stop = pullToClose(element, () => scrim.current, () => closer.current?.click());
    return () => {
      stop();
      leave(element);
    };
  }, []);
  return (
    <Dialog.Portal>
      <Dialog.Overlay ref={veil} className="scrim fixed inset-0 z-40 bg-[var(--scrim)]" />
      <Dialog.Content
        ref={frame}
        role={alert ? "alertdialog" : "dialog"}
        {...(description ? {} : { "aria-describedby": undefined })}
        className="sheet fixed inset-x-0 bottom-0 z-50 mx-auto max-h-[92dvh] max-w-lg overflow-y-auto overscroll-contain rounded-t-sheet bg-raised px-5 pt-6 pb-[max(1.25rem,env(safe-area-inset-bottom))] sm:top-[15%] sm:bottom-auto sm:max-h-[75dvh] sm:rounded-sheet"
      >
        <span aria-hidden="true" className="absolute top-2 left-1/2 h-1.25 w-9 -translate-x-1/2 rounded-full bg-line sm:hidden" />
        {/* Ce que presse le geste de fermeture : Radix ne se ferme que par lui-même. */}
        <Dialog.Close ref={closer} hidden tabIndex={-1} aria-hidden="true" />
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

/**
 * La feuille d'une chose touchée dans une liste. Elle garde son contenu le temps de repartir (sans
 * cela, elle disparaît d'un coup), et repart de zéro à la prochaine ouverture.
 */
export function SheetFor<T>({
  value,
  onClose,
  children,
}: {
  /** Nul : fermée. */
  value: T | null;
  onClose: () => void;
  children: (value: T) => ReactNode;
}) {
  const open = value !== null;
  const [last, setLast] = useState({ value, open, turn: 0 });
  if (open !== last.open || (open && value !== last.value)) {
    setLast({ value: value ?? last.value, open, turn: open && !last.open ? last.turn + 1 : last.turn });
  }
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      {last.value !== null && <Fragment key={last.turn}>{children(last.value)}</Fragment>}
    </Dialog.Root>
  );
}
