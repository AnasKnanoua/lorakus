import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Sheet } from "@/components/ui/sheet";
import { addDays, localDay } from "@/lib/format";
import { todayQuery } from "@/lib/queries";

/**
 * « Pour quand ? » : le mois, et deux raccourcis sous le pouce. Un appui choisit et referme.
 * `past` : un jour déjà passé reste possible (corriger un devoir en retard).
 */
export function DateSheet({
  open,
  value,
  past = false,
  onOpenChange,
  onPick,
  onClear,
}: {
  open: boolean;
  /** AAAA-MM-JJ. */
  value: string | null;
  past?: boolean;
  onOpenChange: (open: boolean) => void;
  onPick: (iso: string) => void;
  /** La date est facultative : « Sans date ». */
  onClear?: () => void;
}) {
  // Le jour du compte ; celui de l'appareil en attendant : la date choisie est toujours affichée.
  const today = useQuery(todayQuery).data?.day ?? localDay(new Date().toISOString());
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Sheet title="Pour quand ?">
        <div className="mt-2">
          <Calendar value={value} today={today} {...(past ? {} : { min: today })} onPick={onPick} />
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2.5">
          <Button
            variant="secondary"
            onClick={() => {
              onPick(addDays(today, 1));
            }}
          >
            Demain
          </Button>
          <Button
            variant="secondary"
            onClick={() => {
              onPick(addDays(today, 7));
            }}
          >
            Dans 7 jours
          </Button>
        </div>
        {onClear && value !== null && (
          <Button variant="quiet" className="mt-2 w-full" onClick={onClear}>
            Sans date
          </Button>
        )}
      </Sheet>
    </Dialog.Root>
  );
}
