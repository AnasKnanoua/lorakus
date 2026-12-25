import { Link, useRouterState } from "@tanstack/react-router";
import { PenLine } from "lucide-react";

import { cn } from "@/lib/cn";
import { useKeyboardOpen } from "@/lib/useKeyboardOpen";
import { PLACES } from "@/navigation";

const PLACE =
  "flex min-h-16 flex-1 flex-col items-center justify-center gap-1 rounded-2xl text-sm font-medium text-ink-muted " +
  "transition-[background-color,color,transform] duration-150 active:scale-[0.97] " +
  "[@media(hover:hover)]:hover:text-ink lg:flex-none";

/**
 * Les trois endroits (D-Z) : Noter, Quoi faire, Mes choses. Toujours visibles, chacun avec son
 * mot ; en bas sur téléphone, à gauche sur ordinateur. Cachés seulement quand le clavier du
 * téléphone est ouvert, pour laisser la place au champ.
 */
export function PlacesBar({ onCapture }: { onCapture: () => void }) {
  const path = useRouterState({ select: (state) => state.location.pathname });
  const typing = useKeyboardOpen();
  return (
    <nav
      aria-label="Aller à"
      className={cn(
        "vt-places flex shrink-0 gap-1 bg-surface px-2 pt-1 pb-[max(0.5rem,env(safe-area-inset-bottom))]",
        "lg:w-28 lg:flex-col lg:pt-3",
        typing && "hidden",
      )}
    >
      <button type="button" aria-label="Noter une idée" onClick={onCapture} className={PLACE}>
        <PenLine aria-hidden="true" className="size-6" />
        Noter
      </button>
      {PLACES.map(({ label, to, icon: Icon, pages }) => {
        const here = pages.includes(path);
        return (
          <Link
            key={to}
            to={to}
            activeProps={{}}
            aria-current={here ? (path === to ? "page" : "true") : undefined}
            className={cn(PLACE, here && "bg-hover text-ink")}
          >
            <Icon aria-hidden="true" className="size-6" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
