import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Sheet } from "@/components/ui/sheet";
import { addDays, localDay } from "@/lib/format";
import { todayQuery } from "@/lib/queries";

/** Le mois, et deux raccourcis sous le pouce. `past` : un jour déjà passé reste possible. */
export function DayPicker({
  value,
  past = false,
  disabled = false,
  onPick,
}: {
  /** AAAA-MM-JJ. */
  value: string | null;
  past?: boolean;
  disabled?: boolean;
  onPick: (iso: string) => void;
}) {
  // Le jour du compte ; celui de l'appareil en attendant : la date choisie est toujours affichée.
  const today = useQuery(todayQuery).data?.day ?? localDay(new Date().toISOString());
  const pick = (iso: string) => {
    if (!disabled) onPick(iso);
  };
  return (
    <>
      <div className="mt-2">
        <Calendar value={value} today={today} {...(past ? {} : { min: today })} onPick={pick} />
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2.5">
        <Button
          variant="secondary"
          disabled={disabled}
          onClick={() => {
            pick(addDays(today, 1));
          }}
        >
          Demain
        </Button>
        <Button
          variant="secondary"
          disabled={disabled}
          onClick={() => {
            pick(addDays(today, 7));
          }}
        >
          Dans 7 jours
        </Button>
      </div>
    </>
  );
}

/**
 * « Pour quand ? », au-dessus d'une autre feuille. Un appui choisit et referme.
 * `past` : un jour déjà passé reste possible (corriger un devoir en retard).
 */
export function DateSheet({
  open,
  value,
  past = false,
  onOpenChange,
  onPick,
  onClear,
  clearLabel,
}: {
  open: boolean;
  /** AAAA-MM-JJ. */
  value: string | null;
  past?: boolean;
  onOpenChange: (open: boolean) => void;
  onPick: (iso: string) => void;
  /** La date est facultative : « Sans date ». */
  onClear?: () => void;
  /** Une autre façon de le dire, proposée même quand rien n'est choisi. */
  clearLabel?: string;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Sheet title="Pour quand ?">
        <DayPicker value={value} past={past} onPick={onPick} />
        {onClear && (value !== null || clearLabel) && (
          <Button variant="quiet" className="mt-2 w-full" onClick={onClear}>
            {clearLabel ?? "Sans date"}
          </Button>
        )}
      </Sheet>
    </Dialog.Root>
  );
}
