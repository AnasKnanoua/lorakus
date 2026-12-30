import { useRouterState } from "@tanstack/react-router";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { refusal } from "@/api/client";
import { isWriting } from "@/navigation";

const SHORT_MS = 2340;
const LONG_MS = 6000; // le temps de lire, puis d'aller toucher « Annuler »
const EXIT_MS = 160; // la sortie de `.toast` (styles.css)

export interface Said {
  text: string;
  /** Défait ce qui vient d'être fait ; un refus ou une panne prend la place du message. */
  undo?: () => Promise<unknown>;
  /** Ce qui s'affiche une fois défait. */
  undone?: string;
  /** Reste aussi longtemps qu'un message qui s'annule. */
  long?: boolean;
}

type Shown = Said & { turn: number; keyboard: boolean };

const NoticeContext = createContext<(said: Said) => void>(() => undefined);

/** Dit un mot bref en bas de l'écran : « Idée notée », ou « Terminé », avec « Annuler ». */
export function useNotice() {
  return useContext(NoticeContext);
}

/** L'état du mot affiché, tenu par la mise en page : il survit au changement de page. */
export function useNoticeHost() {
  const [shown, setShown] = useState<Shown | null>(null);
  // Le dernier geste, pas le focus : un bouton désactivé pendant l'envoi l'a déjà perdu.
  const byKeyboard = useRef(false);
  useEffect(() => {
    const note = (event: Event) => {
      byKeyboard.current = event.type === "keydown";
    };
    window.addEventListener("keydown", note, true);
    window.addEventListener("pointerdown", note, true);
    return () => {
      window.removeEventListener("keydown", note, true);
      window.removeEventListener("pointerdown", note, true);
    };
  }, []);
  const say = useCallback((said: Said) => {
    const keyboard = byKeyboard.current;
    setShown((now) => ({ ...said, keyboard, turn: (now?.turn ?? 0) + 1 }));
  }, []);
  const clear = useCallback(() => {
    setShown(null);
  }, []);
  return useMemo(() => ({ shown, say, clear }), [shown, say, clear]);
}

export const NoticeProvider = NoticeContext.Provider;

/**
 * Le mot bref, au-dessus du bouton « Noter » : par-dessus la page, donc rien ne se décale. La zone
 * reste dans la page même vide : un lecteur d'écran n'annonce que ce qui change dans une zone déjà là.
 * Dans une conversation, il s'efface : il serait sur le champ.
 */
export function Notice({ host: { shown, say, clear } }: { host: ReturnType<typeof useNoticeHost> }) {
  const writing = useRouterState({ select: (state) => isWriting(state.location.pathname) });
  useEffect(() => clear, [writing, clear]); // en y entrant et en en sortant : rien de périmé ne revient
  return (
    <div aria-live="polite" className="pointer-events-none absolute inset-x-4 bottom-21 z-40">
      {shown && !writing && <Toast key={shown.turn} {...shown} onSay={say} onGone={clear} />}
    </div>
  );
}

function Toast({
  text,
  undo,
  undone = "C'est de nouveau à faire.",
  long = undo !== undefined,
  keyboard,
  onSay,
  onGone,
}: Shown & { onSay: (said: Said) => void; onGone: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  const [leaving, setLeaving] = useState(false);
  // La souris est dessus, ou le clavier y est arrivé : le message attend.
  const [held, setHeld] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!leaving && (held || busy)) return undefined;
    const next = leaving ? onGone : () => { setLeaving(true); };
    const timer = setTimeout(next, leaving ? EXIT_MS : long ? LONG_MS : SHORT_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [leaving, held, busy, long, onGone]);

  // Au clavier, le bouton touché vient de disparaître : le focus va à « Annuler ». Au doigt, il ne bouge pas.
  useEffect(() => {
    if (keyboard) button.current?.focus();
  }, [keyboard]);

  async function run(action: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      onSay({ text: undone });
    } catch (error) {
      const refused = refusal(error);
      // Refusé par le serveur : réessayer ne changerait rien. Une panne, si.
      onSay(refused === null ? { text: "Ça n'a pas marché. Réessaie.", undo: action, undone } : { text: refused, long: true });
    }
  }

  return (
    <div
      data-state={leaving ? "closed" : "open"}
      className="toast pointer-events-auto mx-auto flex min-h-14 max-w-sm items-center gap-3 rounded-2xl bg-ink py-1 pr-1 pl-4.5 text-background"
      onPointerEnter={(event) => {
        if (event.pointerType === "mouse") setHeld(true);
      }}
      onPointerLeave={() => {
        setHeld(false);
      }}
      onFocus={(event) => {
        setHeld(event.target.matches(":focus-visible"));
      }}
      onBlur={() => {
        setHeld(false);
      }}
    >
      <p className="line-clamp-2 min-w-0 flex-1 [overflow-wrap:anywhere]">{text}</p>
      {undo && (
        <button
          ref={button}
          type="button"
          aria-busy={busy}
          className="h-12 shrink-0 rounded-[0.875rem] bg-background px-4.5 font-semibold text-ink transition-[scale,opacity] active:scale-[0.97] aria-busy:opacity-60"
          onKeyDown={(event) => {
            // Entrée restée enfoncée depuis « Terminer » n'annule pas ce qu'elle vient de faire.
            if (event.repeat) event.preventDefault();
          }}
          onClick={() => void run(undo)}
        >
          Annuler
        </button>
      )}
    </div>
  );
}
