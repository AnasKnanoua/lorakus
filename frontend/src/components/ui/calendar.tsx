import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { addDays, longDate } from "@/lib/format";

const WEEK = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"] as const;
const CELLS = Array.from({ length: 42 }, (_, index) => index); // six semaines : jamais une ligne de plus ou de moins
const STEPS: Readonly<Record<string, number>> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };

/** Le mois d'à côté, au 1er. */
function shift(month: string, by: number): string {
  const [year = 0, number = 1] = month.split("-").map(Number);
  return new Date(Date.UTC(year, number - 1 + by, 1)).toISOString().slice(0, 10);
}

const MONTH = new Intl.DateTimeFormat("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" });

/**
 * Un mois entier, du lundi au dimanche ; un appui choisit le jour. Au clavier, les flèches vont de
 * jour en jour. `min` : le premier jour possible ; ceux d'avant se voient sans se choisir.
 */
export function Calendar({
  value,
  today,
  min,
  onPick,
}: {
  value: string | null;
  today: string;
  min?: string;
  onPick: (iso: string) => void;
}) {
  const [cursor, setCursor] = useState(value ?? today);
  const [month, setMonth] = useState(`${cursor.slice(0, 7)}-01`);
  const grid = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    grid.current?.querySelector<HTMLElement>(`[data-day="${cursor}"]`)?.focus();
  }, [cursor]);

  const lead = (new Date(`${month}T00:00:00Z`).getUTCDay() + 6) % 7;
  const inMonth = (iso: string) => iso.slice(0, 7) === month.slice(0, 7);
  const allowed = (iso: string) => min === undefined || iso >= min;
  // Un seul jour s'atteint avec Tab : celui où l'on est, sinon le premier possible du mois.
  const first = CELLS.map((cell) => addDays(month, cell - lead)).find((iso) => inMonth(iso) && allowed(iso));
  const stop = inMonth(cursor) && allowed(cursor) ? cursor : first;

  function onKeyDown(event: KeyboardEvent) {
    const step = STEPS[event.key];
    if (step === undefined || stop === undefined) return;
    event.preventDefault();
    const next = addDays(stop, step);
    if (!allowed(next)) return;
    moved.current = true;
    setCursor(next);
    setMonth(`${next.slice(0, 7)}-01`);
  }

  return (
    <div>
      <div className="flex items-center">
        <p aria-live="polite" className="flex-1 pl-2 text-lg font-bold first-letter:uppercase">
          {MONTH.format(new Date(`${month}T00:00:00Z`))}
        </p>
        <Button
          variant="quiet"
          size="icon"
          aria-label="Mois précédent"
          disabled={min !== undefined && month <= min}
          onClick={() => {
            setMonth(shift(month, -1));
          }}
        >
          <ChevronLeft aria-hidden="true" />
        </Button>
        <Button
          variant="quiet"
          size="icon"
          aria-label="Mois suivant"
          onClick={() => {
            setMonth(shift(month, 1));
          }}
        >
          <ChevronRight aria-hidden="true" />
        </Button>
      </div>
      <div aria-hidden="true" className="grid grid-cols-7 py-1.5 text-center text-sm text-ink-muted">
        {WEEK.map((day) => (
          <span key={day}>{day.slice(0, 3)}.</span>
        ))}
      </div>
      <div ref={grid} role="group" aria-label="Jours" className="grid grid-cols-7 grid-rows-[repeat(6,3rem)]" onKeyDown={onKeyDown}>
        {CELLS.map((cell) => {
          const iso = addDays(month, cell - lead);
          if (!inMonth(iso)) return <span key={cell} />;
          const chosen = iso === value;
          return (
            <button
              key={cell}
              type="button"
              data-day={iso}
              aria-label={longDate(iso)}
              aria-pressed={chosen}
              aria-current={iso === today ? "date" : undefined}
              tabIndex={iso === stop ? 0 : -1}
              disabled={!allowed(iso)}
              className="group grid place-items-center tabular-nums focus-visible:outline-none disabled:text-ink-muted disabled:opacity-50"
              onClick={() => {
                onPick(iso);
              }}
            >
              <span
                className={cn(
                  "grid size-11 place-items-center rounded-full transition-[background-color,scale] group-focus-visible:outline-2 group-focus-visible:outline-accent group-enabled:group-hover:bg-hover group-enabled:group-active:scale-[0.92]",
                  iso === today && "font-bold text-accent",
                  chosen && "bg-accent font-bold text-accent-ink group-enabled:group-hover:bg-accent",
                )}
              >
                {Number(iso.slice(8))}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
