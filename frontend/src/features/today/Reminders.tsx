import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronDown, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { answerReminder, postponeReminder, reminderPage, type Comeback, type Reminder } from "@/api/notifications";
import { Button, buttonVariants } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { Later } from "@/features/now/Later";
import { cn } from "@/lib/cn";
import { remindersQuery } from "@/lib/queries";

import { WhyContent } from "./WhyDialog";

/** Une carte repoussée : la réponse prend sa place, jusqu'à ce que le serveur la rende. */
interface Postponed {
  reminder: Reminder;
  comeback: Comeback;
  place: number;
  at: number;
}

/**
 * Les rappels de niveau 1 (P5, ADR 0042), en tête de Ma journée : un seul à la fois, en deux ou
 * trois lignes, les autres derrière « 2 autres rappels ». Le toucher ouvre une feuille qui dit
 * tout. Un rappel affiché compte comme vu : aucune notification ne le suivra. Un rappel replié
 * n'est donc pas marqué. « Plus tard » demande une notification et met à la place du rappel
 * l'heure choisie et sa raison ; chaque rappel garde la sienne. Trois au plus, choisis par le
 * serveur.
 */
export function Reminders({ timeZone }: { timeZone: string }) {
  const reminders = useQuery(remindersQuery);
  const queryClient = useQueryClient();
  const marked = useRef(new Set<string>());
  const list = useRef<HTMLUListElement>(null);
  const closed = useRef(false);
  const [unfolded, setUnfolded] = useState(false);
  const [opened, setOpened] = useState<Reminder | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [postponed, setPostponed] = useState<Postponed[]>([]);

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
  const visible = unfolded ? shown : shown.slice(0, 1);
  const others = shown.length - 1;

  const onScreen = visible.flatMap((item) => ("comeback" in item ? [] : [item.id])).join(" ");
  useEffect(() => {
    for (const id of onScreen.split(" ").filter(Boolean)) {
      if (marked.current.has(id)) continue;
      marked.current.add(id);
      // Affiché = vu. Un échec ici n'a rien de grave : au pire, une notification suivra.
      void answerReminder(id, "seen").catch(() => undefined);
    }
    // Le bouton touché est parti avec son rappel : le focus va au suivant, s'il y en a un.
    if (closed.current) list.current?.querySelector("button")?.focus();
    closed.current = false;
  }, [onScreen]);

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
        closed.current = true;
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
    <section aria-label="Rappels">
      <div className="overflow-hidden rounded-card bg-raised">
        <ul ref={list} aria-label="Rappels" className="divide-y divide-line">
          {visible.map((item, place) =>
            "comeback" in item ? (
              <li key={item.reminder.id} className="px-4 py-3">
                <PostponedTitle>{item.reminder.title}</PostponedTitle>
                <div className="flex flex-wrap items-center gap-2">
                  <Later
                    compact
                    id={item.reminder.id}
                    comeback={item.comeback}
                    timeZone={timeZone}
                    onChange={(comeback) => {
                      changeHour(item.reminder.id, comeback);
                    }}
                  />
                </div>
              </li>
            ) : (
              <li key={item.id} className="flex items-center pr-1">
                <button
                  type="button"
                  className="min-h-15.5 min-w-0 flex-1 py-2 pl-4 text-left"
                  onClick={() => {
                    setOpened(item);
                  }}
                >
                  {/* Trois lignes en tout : la tâche suit le nom de son cours, parfois long. */}
                  <span className="line-clamp-3 [overflow-wrap:anywhere]">
                    <span className="block font-semibold">{item.title}</span>{" "}
                    <span className="block text-sm text-ink-muted">{item.body}</span>
                  </span>
                </button>
                <Button
                  variant="quiet"
                  size="sm"
                  className="px-3 text-accent"
                  disabled={busy === item.id}
                  onClick={() => void answer(item, place, "later")}
                >
                  Plus tard
                </Button>
                <Button
                  variant="quiet"
                  size="icon"
                  aria-label={`Fermer le rappel : ${item.title}`}
                  disabled={busy === item.id}
                  onClick={() => void answer(item, place, "close")}
                >
                  <X aria-hidden="true" />
                </Button>
              </li>
            ),
          )}
        </ul>
        {others > 0 && (
          <button
            type="button"
            aria-expanded={unfolded}
            className="flex min-h-12 w-full items-center border-t border-line pr-4 pl-4 text-sm font-medium text-ink-muted"
            onClick={() => {
              setUnfolded(!unfolded);
            }}
          >
            <span className="flex-1 text-left">{others === 1 ? "1 autre rappel" : `${String(others)} autres rappels`}</span>
            <ChevronDown aria-hidden="true" className={cn("size-5 transition-transform", unfolded && "rotate-180")} />
          </button>
        )}
      </div>
      {failed && (
        <p role="alert" className="px-4 pt-2 text-sm text-danger">
          Ta réponse n'a pas pu être enregistrée. Réessaie.
        </p>
      )}
      <Dialog.Root
        open={opened !== null}
        onOpenChange={(next) => {
          if (!next) setOpened(null);
        }}
      >
        {opened && (
          <ReminderContent
            reminder={opened}
            timeZone={timeZone}
            onAnswer={(action) => {
              setOpened(null);
              const place = shown.findIndex((item) => !("comeback" in item) && item.id === opened.id);
              void answer(opened, Math.max(place, 0), action);
            }}
          />
        )}
      </Dialog.Root>
    </section>
  );
}

/** Un rappel touché : son texte entier, où il mène, et pourquoi il est là. */
function ReminderContent({
  reminder,
  timeZone,
  onAnswer,
}: {
  reminder: Reminder;
  timeZone: string;
  onAnswer: (action: "close" | "later") => void;
}) {
  const [why, setWhy] = useState(false);
  const page = reminderPage(reminder.url);
  return (
    <Sheet title={reminder.title} description={reminder.body}>
      <div className="mt-5 flex flex-col gap-2.5">
        {page && (
          <Link to={page} className={cn(buttonVariants({ variant: "primary" }), "w-full")}>
            Ouvrir
          </Link>
        )}
        <div className="flex gap-2.5">
          <Button
            variant="secondary"
            className="flex-1"
            onClick={() => {
              onAnswer("later");
            }}
          >
            Plus tard
          </Button>
          <Button
            variant={page ? "secondary" : "primary"}
            className="flex-1"
            onClick={() => {
              onAnswer("close");
            }}
          >
            OK
          </Button>
        </div>
      </div>
      {why ? (
        <WhyContent id={reminder.id} timeZone={timeZone} />
      ) : (
        <Button
          variant="quiet"
          className="mt-2 w-full"
          onClick={() => {
            setWhy(true);
          }}
        >
          Pourquoi ce rappel ?
        </Button>
      )}
    </Sheet>
  );
}

/** Le bouton touché vient de disparaître : le focus va au titre, pour un lecteur d'écran. */
function PostponedTitle({ children }: { children: string }) {
  const title = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    title.current?.focus();
  }, []);
  return (
    <p ref={title} tabIndex={-1} className="font-semibold outline-none [overflow-wrap:anywhere]">
      {children}
    </p>
  );
}
