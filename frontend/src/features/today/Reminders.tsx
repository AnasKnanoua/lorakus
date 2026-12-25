import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";

import { answerReminder, postponeReminder, reminderPage, type Comeback, type Reminder } from "@/api/notifications";
import { Button, buttonVariants } from "@/components/ui/button";
import { Later } from "@/features/now/Later";
import { remindersQuery } from "@/lib/queries";

import { WhyDialog } from "./WhyDialog";

/** Une carte repoussée : la réponse prend sa place, jusqu'à ce que le serveur la rende. */
interface Postponed {
  reminder: Reminder;
  comeback: Comeback;
  place: number;
  at: number;
}

/**
 * « À noter » (P5, ADR 0042) : les rappels de niveau 1, en tête de Ma journée. Une carte
 * affichée compte comme vue : aucune notification ne la suivra, sauf après « Plus tard », qui
 * en demande une et met à la place de la carte l'heure choisie et sa raison ; chaque rappel
 * garde la sienne. Trois cartes au plus, choisies par le serveur.
 */
export function Reminders({ timeZone }: { timeZone: string }) {
  const reminders = useQuery(remindersQuery);
  const queryClient = useQueryClient();
  const marked = useRef(new Set<string>());
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [postponed, setPostponed] = useState<Postponed[]>([]);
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

  const cards = reminders.data ?? [];
  // Une réponse vaut jusqu'à l'heure dite : ensuite, seul le serveur sait si la carte revient. Elle
  // cède aussi la place à une carte rendue par une lecture faite après elle.
  const waiting = postponed.filter(({ reminder, comeback, at }) => {
    const read = reminders.dataUpdatedAt;
    if (comeback.returns_at !== null && read >= Date.parse(comeback.returns_at)) return false;
    return read <= at || !cards.some((card) => card.id === reminder.id);
  });
  const shown: (Reminder | Postponed)[] = cards.filter((card) => !waiting.some((w) => w.reminder.id === card.id));
  for (const item of [...waiting].sort((a, b) => a.place - b.place)) shown.splice(item.place, 0, item);
  if (shown.length === 0) return null;

  async function answer(reminder: Reminder, place: number, action: "close" | "later") {
    setFailed(false);
    setBusy(reminder.id); // une seule réponse à la fois : « OK » juste après « Plus tard » l'annulerait
    try {
      if (action === "later") {
        const comeback = await postponeReminder(reminder.id);
        setPostponed((all) => [
          ...all.filter((p) => p.reminder.id !== reminder.id),
          { reminder, comeback, place, at: Date.now() },
        ]);
      } else {
        await answerReminder(reminder.id, action);
        setPostponed((all) => all.map((p) => (p.place > place ? { ...p, place: p.place - 1 } : p)));
      }
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    } catch {
      setFailed(true);
    } finally {
      setBusy(null);
    }
  }

  function changeHour(id: string, comeback: Comeback) {
    setPostponed((all) => all.map((p) => (p.reminder.id === id ? { ...p, comeback, at: Date.now() } : p)));
  }

  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="px-3 pb-1 text-sm font-medium text-ink-faint">
        À noter
      </h2>
      <ul aria-label="À noter" className="flex flex-col gap-2">
        {shown.map((item, place) =>
          "comeback" in item ? (
            <li key={item.reminder.id} className="flex flex-col gap-3 rounded-2xl border border-line px-4 py-3">
              <PostponedTitle>{item.reminder.title}</PostponedTitle>
              <Later
                id={item.reminder.id}
                comeback={item.comeback}
                timeZone={timeZone}
                onChange={(comeback) => {
                  changeHour(item.reminder.id, comeback);
                }}
              />
            </li>
          ) : (
            <li key={item.id} className="rounded-2xl border border-line px-4 py-3">
              <p className="text-base font-medium text-ink">{item.title}</p>
              <p className="mt-0.5 text-sm text-ink-muted [overflow-wrap:anywhere]">{item.body}</p>
              <div className="mt-2 flex flex-wrap items-center gap-1">
                {reminderPage(item.url) && (
                  <Link
                    to={reminderPage(item.url) ?? "/today"}
                    aria-label={`Ouvrir : ${item.title}`}
                    className={buttonVariants({ variant: "primary", size: "sm" })}
                  >
                    Ouvrir
                  </Link>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy === item.id}
                  onClick={() => void answer(item, place, "close")}
                >
                  OK
                </Button>
                <Button
                  variant="quiet"
                  size="sm"
                  disabled={busy === item.id}
                  onClick={() => void answer(item, place, "later")}
                >
                  Plus tard
                </Button>
                <WhyDialog reminder={item} timeZone={timeZone} />
              </div>
            </li>
          ),
        )}
      </ul>
      {failed && (
        <p role="alert" className="px-3 pt-2 text-sm text-danger">
          Ta réponse n'a pas pu être enregistrée. Réessaie.
        </p>
      )}
    </section>
  );
}

/** Le bouton touché vient de disparaître : le focus va au titre, pour un lecteur d'écran. */
function PostponedTitle({ children }: { children: string }) {
  const title = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    title.current?.focus();
  }, []);
  return (
    <p ref={title} tabIndex={-1} className="text-base font-medium text-ink outline-none [overflow-wrap:anywhere]">
      {children}
    </p>
  );
}
