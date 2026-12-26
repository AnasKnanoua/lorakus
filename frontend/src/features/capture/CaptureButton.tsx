import * as Dialog from "@radix-ui/react-dialog";
import { useRouterState } from "@tanstack/react-router";
import { Lightbulb, Plus } from "lucide-react";
import { useEffect, useState, type ComponentType } from "react";

import { Sheet } from "@/components/ui/sheet";
import { AddCalendar } from "@/features/calendars/AddCalendar";
import { AddFact } from "@/features/memory/AddFact";
import { cn } from "@/lib/cn";
import { inConversation } from "@/navigation";

import { CaptureForm, EMPTY, TITLES, type Draft, type Kind } from "./CaptureForm";
import { usePlace } from "./place";
import { MARGIN_PX, useLongPressMove } from "./useLongPressMove";

const NOTED_MS = 2500; // la sortie de `.toast` finit alors (styles.css)
const HEIGHT_PX = 58;

/** Les pages qui n'ont pas de quoi noter, mais une chose à ajouter : même bouton, leur formulaire. */
const ADD: Readonly<Record<string, { label: string; title: string; Form: ComponentType<{ onDone: (said: string) => void }> }>> = {
  "/calendriers": { label: "Calendrier", title: "Ajouter un calendrier", Form: AddCalendar },
  "/memoire": { label: "Souvenir", title: "Ajouter un souvenir", Form: AddFact },
};

/** Les pages qui disent déjà quoi noter : le bouton porte ce mot, et la feuille ne le demande plus. */
const FIXED: Readonly<Record<string, { kind: Kind; label: string }>> = {
  "/academic": { kind: "homework", label: "Devoir" },
  "/projets": { kind: "project", label: "Projet" },
  "/idees": { kind: "idea", label: "Idée" },
};

/**
 * « Noter » (PR 62, D-AC), sur chaque page sauf dans une conversation, où l'on écrit déjà : un
 * appui, la phrase, « Noter ». Une idée par défaut ; ce que la page contient dans `FIXED`. Aucune carte
 * de confirmation : c'est l'utilisateur lui-même qui écrit (D6).
 *
 * Un appui long le déplace (useLongPressMove) ; Réglages le change de côté sans geste. Il est posé
 * dans la page (`main`), donc jamais sur la barre du bas ; le bas des pages (`pb-28`) laisse
 * passer leur dernière ligne au-dessus.
 */
export function CaptureButton({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const path = useRouterState({ select: (state) => state.location.pathname });
  const fixed = FIXED[path];
  const adds = ADD[path];
  const label = fixed?.label ?? adds?.label;
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [noted, setNoted] = useState<string | null>(null);
  const place = usePlace();
  const { button, handlers } = useLongPressMove(() => {
    onOpenChange(true);
  });

  useEffect(() => {
    if (noted === null) return undefined;
    const timer = setTimeout(() => {
      setNoted(null);
    }, NOTED_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [noted]);

  const shown: Draft = {
    ...draft,
    kind: fixed?.kind ?? draft.kind,
    exam: fixed?.kind === "homework" && draft.exam, // le choix n'est montré que dans Cours
  };
  const Icon = label ? Plus : Lightbulb;
  const done = (said: string) => {
    onOpenChange(false);
    setNoted(said);
  };
  if (inConversation(path)) return null;
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Trigger asChild>
        <button
          ref={button}
          type="button"
          style={{
            [place.left ? "left" : "right"]: MARGIN_PX,
            bottom: `calc(${String(MARGIN_PX)}px + ${String(place.up)} * (100% - ${String(2 * MARGIN_PX + HEIGHT_PX)}px))`,
            height: HEIGHT_PX,
          }}
          className={cn(
            "vt-capture absolute z-30 flex touch-none items-center gap-2 rounded-full pr-5 pl-4 font-semibold shadow-float select-none",
            "transition-[scale,box-shadow] duration-200 active:scale-[0.97] data-lifted:scale-[1.14]",
            label ? "bg-accent text-accent-ink" : "bg-raised text-kind-idea dark:bg-soft",
          )}
          {...handlers}
        >
          <Icon aria-hidden="true" className="size-6.5" />
          {label ?? "Noter"}
        </button>
      </Dialog.Trigger>
      {noted !== null && (
        <p
          role="status"
          className="absolute inset-x-4 bottom-4 z-40 toast mx-auto flex min-h-14 max-w-sm items-center rounded-2xl bg-ink px-4.5 text-background"
        >
          {noted}
        </p>
      )}
      {adds ? (
        <Sheet title={adds.title}>
          <adds.Form onDone={done} />
        </Sheet>
      ) : (
        <Sheet title={TITLES[shown.kind]} hideTitle keeps>
          <CaptureForm
            draft={shown}
            fixed={fixed !== undefined}
            onChange={(next) => {
              setDraft((now) => ({ ...now, ...next }));
            }}
            onDone={(said) => {
              setDraft(EMPTY);
              done(said);
            }}
          />
        </Sheet>
      )}
    </Dialog.Root>
  );
}
