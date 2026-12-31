import * as Dialog from "@radix-ui/react-dialog";
import { useRouterState } from "@tanstack/react-router";
import { Lightbulb, Plus } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ComponentType } from "react";

import { useNotice } from "@/components/Notice";
import { Sheet } from "@/components/ui/sheet";
import { AddCalendar } from "@/features/calendars/AddCalendar";
import { AddFact } from "@/features/memory/AddFact";
import { cn } from "@/lib/cn";
import { isWriting } from "@/navigation";

import { CaptureForm, EMPTY, TITLES, type Draft, type Kind } from "./CaptureForm";
import { usePlace } from "./place";
import { forgetShare, lastShare } from "./share";
import { MARGIN_PX, useLongPressMove } from "./useLongPressMove";

const HEIGHT_PX = 58;
/** Le temps que la feuille reparte avant de montrer un autre partage : on voit que c'en est un autre. */
const NEXT_SHARE_MS = 400;

/** Les pages qui n'ont pas de quoi noter, mais une chose à ajouter : même bouton, leur formulaire. */
const ADD: Readonly<Record<string, { label: string; title: string; Form: ComponentType<{ onDone: (said: string) => void }> }>> = {
  "/calendriers": { label: "Calendrier", title: "Ajouter un calendrier", Form: AddCalendar },
  "/memoire": { label: "Souvenir", title: "Ajouter un souvenir", Form: AddFact },
};

/** Les pages qui disent déjà quoi noter : le bouton porte ce mot, et la feuille ne propose que cela. */
const FIXED: Readonly<Record<string, { kinds: readonly [Kind, ...Kind[]]; label: string }>> = {
  "/academic": { kinds: ["homework", "exam"], label: "Devoir" },
  "/projets": { kinds: ["project"], label: "Projet" },
  "/idees": { kinds: ["idea"], label: "Idée" },
};
const ALL = ["idea", "homework", "exam", "project"] as const;

/**
 * « Noter » (PR 62, D-AC), sur chaque page sauf dans une conversation, où l'on écrit déjà : un
 * appui, la phrase, « Noter ». Une idée par défaut ; ce que la page contient dans `FIXED`. Aucune carte
 * de confirmation : c'est l'utilisateur lui-même qui écrit (D6).
 *
 * « Partager → Lorakus » (D-AL) ouvre la même feuille, déjà remplie. Noté ou fermé, le partage
 * quitte le téléphone ; fermé, son texte reste dans « Noter » comme tout ce qu'on y écrit.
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
  const say = useNotice();
  const place = usePlace();
  const { button, handlers } = useLongPressMove(() => {
    onOpenChange(true);
  });

  const [shared, setShared] = useState<string | null>(null);
  const writing = isWriting(path);
  // Ce qui est vrai au moment où une réponse arrive, pas quand elle a été demandée.
  const now = useRef({ busy: false, sending: false });
  useEffect(() => {
    now.current.busy = open || writing;
  }, [open, writing]);
  const showShare = useCallback(
    (text: string | null) => {
      // Rien ne remplace ce qu'il est en train d'écrire : le partage attend la prochaine ouverture.
      if (text === null || now.current.busy) return;
      setShared(text);
      setDraft({ ...EMPTY, text });
      onOpenChange(true);
    },
    [onOpenChange],
  );
  useEffect(() => {
    void lastShare().then(showShare);
  }, [showShare]);
  const change = (next: boolean) => {
    // Fermée pendant l'envoi : le partage reste jusqu'à ce que ce soit noté.
    if (!next && shared !== null && !now.current.sending) {
      void forgetShare(shared);
      setShared(null);
    }
    onOpenChange(next);
  };

  // Un partage peut être n'importe quoi, même sur une page qui n'attend qu'un projet.
  const kinds = shared === null ? (fixed?.kinds ?? ALL) : ALL;
  const shown: Draft = { ...draft, kind: kinds.find((kind) => kind === draft.kind) ?? kinds[0] };
  const Icon = label ? Plus : Lightbulb;
  const done = (said: string) => {
    setShared(null);
    onOpenChange(false);
    say({ text: said });
    if (shared !== null) {
      // Un partage plus ancien attend peut-être encore : lu une fois celui-ci effacé.
      const forgotten = forgetShare(shared);
      setTimeout(() => void forgotten.then(lastShare).then(showShare), NEXT_SHARE_MS);
    }
  };
  if (writing) return null;
  return (
    <Dialog.Root open={open} onOpenChange={change}>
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
      {adds && shared === null ? (
        <Sheet title={adds.title}>
          <adds.Form onDone={done} />
        </Sheet>
      ) : (
        <Sheet title={TITLES[shown.kind]} hideTitle keeps>
          <CaptureForm
            draft={shown}
            kinds={kinds}
            onChange={(next) => {
              setDraft((now) => ({ ...now, ...next }));
            }}
            onSend={() => {
              now.current.sending = true;
            }}
            onFailed={(why) => {
              now.current.sending = false;
              if (!now.current.busy) say({ text: why, long: true });
            }}
            onDone={(said) => {
              now.current.sending = false;
              setDraft(EMPTY);
              done(said);
            }}
          />
        </Sheet>
      )}
    </Dialog.Root>
  );
}
