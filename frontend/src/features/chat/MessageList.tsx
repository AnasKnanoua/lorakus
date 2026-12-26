import { useEffect, useRef, type ReactNode } from "react";

/** Le temps d'un double appui. */
const SETTLE_MS = 500;

/**
 * Fil des messages. Defile vers le bas quand du contenu arrive, sauf si l'utilisateur est
 * remonte lire plus haut. role="log" : les lecteurs d'ecran annoncent les ajouts, mais pas
 * chaque morceau pendant l'ecriture (aria-busy). Le bas est degage pour le champ flottant ;
 * en haut, un fondu fait disparaitre le texte sous la barre au lieu de le couper net.
 * `after` : au bout du fil, a droite, donc pres du pouce et jamais par-dessus un texte. Un fil court
 * le laisse juste au-dessus du champ : en bas du fil, il est toujours au meme endroit de l'ecran.
 */
export function MessageList({ children, after, busy }: { children: ReactNode; after?: ReactNode; busy: boolean }) {
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const log = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) {
      el.scrollTop = el.scrollHeight;
    }
  });

  // Une carte validee perd ses boutons et le fil raccourcit : ce qui remonte alors sous le doigt ne
  // doit pas recevoir un second appui destine a la carte.
  useEffect(() => {
    if (!log.current) return undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const observer = new ResizeObserver(() => {
      if (!end.current) return;
      end.current.style.pointerEvents = "none";
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (end.current) end.current.style.pointerEvents = "";
      }, SETTLE_MS);
    });
    observer.observe(log.current);
    return () => {
      observer.disconnect();
      clearTimeout(timer);
    };
  }, []);

  return (
    <div
      ref={scroller}
      onScroll={(e) => {
        const el = e.currentTarget;
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
      }}
      className="min-h-0 flex-1 overflow-y-auto [overflow-anchor:none] [mask-image:linear-gradient(to_bottom,transparent,#000_1.25rem)]"
    >
      <div className="mx-auto flex min-h-full max-w-3xl flex-col">
        <div ref={log} role="log" aria-live="polite" aria-busy={busy} className="flex flex-col gap-6 px-4 pt-4 sm:px-6">
          {children}
        </div>
        <div ref={end} className="mt-auto flex justify-end px-4 pt-6 pb-28 sm:px-6">
          {after}
        </div>
      </div>
    </div>
  );
}
