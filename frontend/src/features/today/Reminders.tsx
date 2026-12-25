import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";

import { answerReminder, postponeReminder, reminderPage } from "@/api/notifications";
import { Button, buttonVariants } from "@/components/ui/button";
import { comebackText } from "@/features/now/comeback";
import { remindersQuery } from "@/lib/queries";

import { WhyDialog } from "./WhyDialog";

/**
 * « À noter » (P5, ADR 0042) : les rappels de niveau 1, en tête de Ma journée. Une carte
 * affichée compte comme vue : aucune notification ne la suivra. « OK » la ferme, « Plus tard »
 * la cache et en demande une nouvelle, à l'heure dite sous la liste. Trois au plus, choisies par le serveur.
 */
export function Reminders({ timeZone }: { timeZone: string }) {
  const reminders = useQuery(remindersQuery);
  const queryClient = useQueryClient();
  const marked = useRef(new Set<string>());
  const [failed, setFailed] = useState(false);
  const [later, setLater] = useState<string | null>(null);
  const titleId = useId();

  useEffect(() => {
    for (const reminder of reminders.data ?? []) {
      if (!marked.current.has(reminder.id)) {
        marked.current.add(reminder.id);
        // Affichée = vue. Un échec ici n'a rien de grave : au pire, une notification suivra.
        void answerReminder(reminder.id, "seen").catch(() => undefined);
      }
    }
  }, [reminders.data]);

  const note = later !== null && (
    <p role="status" className="px-3 pt-2 text-sm text-ink-muted">
      {later}
    </p>
  );
  if (!reminders.data || reminders.data.length === 0) return note || null;

  async function answer(id: string, action: "close" | "later") {
    setFailed(false);
    setLater(null);
    try {
      if (action === "later") setLater(comebackText(await postponeReminder(id), timeZone));
      else await answerReminder(id, action);
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    } catch {
      setFailed(true);
    }
  }

  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="px-3 pb-1 text-sm font-medium text-ink-faint">
        À noter
      </h2>
      <ul aria-label="À noter" className="flex flex-col gap-2">
        {reminders.data.map((reminder) => (
          <li key={reminder.id} className="rounded-2xl border border-line px-4 py-3">
            <p className="text-base font-medium text-ink">{reminder.title}</p>
            <p className="mt-0.5 text-sm text-ink-muted [overflow-wrap:anywhere]">{reminder.body}</p>
            <div className="mt-2 flex flex-wrap items-center gap-1">
              {reminderPage(reminder.url) && (
                <Link
                  to={reminderPage(reminder.url) ?? "/today"}
                  aria-label={`Ouvrir : ${reminder.title}`}
                  className={buttonVariants({ variant: "primary", size: "sm" })}
                >
                  Ouvrir
                </Link>
              )}
              <Button variant="outline" size="sm" onClick={() => void answer(reminder.id, "close")}>
                OK
              </Button>
              <Button variant="quiet" size="sm" onClick={() => void answer(reminder.id, "later")}>
                Plus tard
              </Button>
              <WhyDialog reminder={reminder} timeZone={timeZone} />
            </div>
          </li>
        ))}
      </ul>
      {note}
      {failed && (
        <p role="alert" className="px-3 pt-2 text-sm text-danger">
          Ta réponse n'a pas pu être enregistrée. Réessaie.
        </p>
      )}
    </section>
  );
}
