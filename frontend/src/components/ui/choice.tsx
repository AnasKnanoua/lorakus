import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";

/** Des choix l'un sous l'autre dans une feuille, comme dans Rappels. */
export function Choices({ children }: { children: ReactNode }) {
  return <div className="overflow-hidden rounded-field bg-soft">{children}</div>;
}

/** Ce qui est compris ou choisi, à droite de son nom ; vide, une pastille « Choisir ». Un appui le change. */
export function Choice({
  label,
  value,
  empty = "Choisir",
  onPress,
}: {
  label: string;
  value: string | null;
  empty?: string;
  onPress: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onPress}
      className="relative flex min-h-13.5 w-full items-center gap-3 py-2 pr-2.5 pl-4 text-left transition-colors before:absolute before:inset-x-0 before:top-0 before:h-0.5 before:bg-raised first:before:hidden hover:bg-hover focus-visible:-outline-offset-3"
    >
      <span className="shrink-0 text-ink-muted">{label}</span>{" "}
      <span className="min-w-0 flex-1 text-right font-medium">
        {value === null ? (
          <span className="inline-block rounded-full bg-raised px-3.5 py-1 text-accent">{empty}</span>
        ) : (
          <span className="line-clamp-2 [overflow-wrap:anywhere]">{value}</span>
        )}
      </span>
      <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-ink-muted opacity-60" />
    </button>
  );
}
