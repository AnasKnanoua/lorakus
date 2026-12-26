import { Link, useRouterState } from "@tanstack/react-router";

import { cn } from "@/lib/cn";
import { useKeyboardOpen } from "@/lib/useKeyboardOpen";
import { PLACES, inConversation, isAt } from "@/navigation";

/**
 * La barre du bas (D-AC, téléphone seulement) : quatre endroits, chacun avec son mot, toujours à
 * la même place. Elle s'efface dans une conversation, et quand le clavier du téléphone est
 * ouvert, pour laisser la place au champ.
 */
export function PlacesBar() {
  const path = useRouterState({ select: (state) => state.location.pathname });
  const typing = useKeyboardOpen();
  return (
    <nav
      aria-label="Aller à"
      className={cn(
        "vt-places flex shrink-0 border-t border-line bg-surface px-2 pt-1.5 pb-[max(0.5rem,env(safe-area-inset-bottom))] lg:hidden",
        (typing || inConversation(path)) && "hidden",
      )}
    >
      {PLACES.map((place) => {
        const { label, to, icon: Icon } = place;
        const here = isAt(place, path);
        return (
          <Link
            key={to}
            to={to}
            activeProps={{}}
            aria-current={here ? (path === to ? "page" : "true") : undefined}
            className={cn(
              "flex min-h-13.5 flex-1 flex-col items-center justify-center gap-0.5 rounded-field text-xs transition-colors",
              here ? "font-semibold text-accent" : "font-medium text-ink-muted",
            )}
          >
            <Icon aria-hidden="true" className="size-6" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
