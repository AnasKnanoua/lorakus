import { useEffect, useRef, type ReactNode } from "react";

/**
 * Fil des messages. Defile vers le bas quand du contenu arrive, sauf si l'utilisateur est
 * remonte lire plus haut. role="log" : les lecteurs d'ecran annoncent les ajouts, mais pas
 * chaque morceau pendant l'ecriture (aria-busy). Le bas est degage pour le champ flottant ;
 * en haut, un fondu fait disparaitre le texte sous la barre au lieu de le couper net.
 * `after` : au bout du fil, a droite, donc pres du pouce et jamais par-dessus un texte.
 */
export function MessageList({ children, after, busy }: { children: ReactNode; after?: ReactNode; busy: boolean }) {
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  useEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) {
      el.scrollTop = el.scrollHeight;
    }
  });

  return (
    <div
      ref={scroller}
      onScroll={(e) => {
        const el = e.currentTarget;
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
      }}
      className="min-h-0 flex-1 overflow-y-auto [overflow-anchor:none] [mask-image:linear-gradient(to_bottom,transparent,#000_1.25rem)]"
    >
      <div
        role="log"
        aria-live="polite"
        aria-busy={busy}
        className="mx-auto flex max-w-3xl flex-col gap-6 px-4 pt-4 sm:px-6"
      >
        {children}
      </div>
      <div className="mx-auto flex max-w-3xl justify-end px-4 pt-6 pb-32 sm:px-6">{after}</div>
    </div>
  );
}
