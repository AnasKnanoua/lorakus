import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Check, ChevronRight, MessageCircle, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import { decideCards, retimeCard, type CardStatus, type WaitingLine } from "@/api/tools";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { List, RowCheck, RowResult, RowText } from "@/components/ui/list";
import { Sheet } from "@/components/ui/sheet";
import { addDays, daysBetween, localDay, shortDay } from "@/lib/format";
import { waitingQuery } from "@/lib/queries";

/** Ce que Lorakus doit relire ailleurs une fois une ligne décidée. */
const CHANGED = [["tools"], ["planning"], ["academic"], ["projects"], ["reminders"], ["assistant", "conversation"]];
const FAILED = "Ça n'a pas marché. Vérifie ta connexion et réessaie.";

type Decided = WaitingLine & { status: Exclude<CardStatus, "pending">; place: number };

const BECAME: Record<Decided["status"], string> = {
  confirmed: "Noté",
  cancelled: "Refusé : rien n'est noté",
  replaced: "Pas noté : remplacé par une carte plus récente",
  expired: "Pas noté : expiré, redemande-le si besoin",
};

/**
 * Ce qu'il a dicté et pas encore confirmé (D-AR) : rien n'en est noté. Une ligne en haut de Ma
 * journée, la liste derrière. Rien n'y est coché d'avance : il a pu changer d'avis depuis.
 */
export function ToConfirm({ today, timeZone }: { today: string; timeZone: string }) {
  const waiting = useQuery(waitingQuery);
  const [shown, setShown] = useState(false);
  // Toutes les lignes de la liste, celles à retirer ou à changer comprises : il doit retrouver ce nombre.
  const count = waiting.data ? waiting.data.lines.length + waiting.data.more : 0;
  return (
    <Dialog.Root open={shown} onOpenChange={setShown}>
      {waiting.isError && !waiting.data && (
        <p className="px-4.5 text-sm text-danger">Je n'arrive pas à lire ce qui attend ta confirmation. Nouvel essai dans une minute.</p>
      )}
      {count > 0 && (
        <Dialog.Trigger className="flex min-h-13.5 w-full items-center rounded-card bg-raised pr-3.5 pl-4.5 font-semibold transition-[scale] active:scale-[0.98]">
          <span className="flex-1 text-left">
            {count} {count > 1 ? "choses" : "chose"} à confirmer
          </span>
          <ChevronRight aria-hidden="true" className="size-6 text-ink-muted" />
        </Dialog.Trigger>
      )}
      <Sheet title="À confirmer" description="Pas encore noté. Coche ce que tu gardes.">
        <Lines
          lines={waiting.data?.lines ?? []}
          more={waiting.data?.more ?? 0}
          today={today}
          timeZone={timeZone}
          onClose={() => {
            setShown(false);
          }}
        />
      </Sheet>
    </Dialog.Root>
  );
}

function Lines({
  lines,
  more,
  today,
  timeZone,
  onClose,
}: {
  lines: WaitingLine[];
  more: number;
  today: string;
  timeZone: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [decided, setDecided] = useState<readonly Decided[]>([]);
  const [errors, setErrors] = useState<ReadonlyMap<string, string>>(new Map());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Une ligne décidée garde sa place et dit ce qu'elle est devenue, jusqu'à la fermeture.
  const done = new Map(decided.map((line) => [line.confirmation_id, line]));
  const waiting = lines.filter((line) => !done.has(line.confirmation_id));
  const all: WaitingLine[] = [...waiting];
  for (const line of [...decided].sort((a, b) => a.place - b.place)) all.splice(line.place, 0, line);
  const chosen = waiting.filter((line) => line.problem === null && ticked.has(line.confirmation_id));

  async function act(task: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch {
      setError(FAILED);
    } finally {
      // Même après un échec : peut-être fait quand même, seule la réponse s'est perdue.
      await Promise.all(CHANGED.map((queryKey) => queryClient.invalidateQueries({ queryKey })));
      setBusy(false);
    }
  }

  function decide(asked: readonly WaitingLine[], confirm: boolean) {
    const ids = asked.map((line) => line.confirmation_id);
    void act(async () => {
      const outcome = await decideCards(confirm ? ids : [], confirm ? [] : ids);
      if (outcome.kind === "error") {
        setError(outcome.message);
        return;
      }
      const results = new Map(outcome.lines.map((line) => [line.confirmation_id, line]));
      setErrors(new Map(outcome.lines.flatMap((line) => (line.error ? [[line.confirmation_id, line.error] as const] : []))));
      setDecided((before) => [
        ...before,
        ...asked.flatMap((line) => {
          const status = results.get(line.confirmation_id)?.status;
          return status && status !== "pending" ? [{ ...line, status, place: all.indexOf(line) }] : [];
        }),
      ]);
    });
  }

  return (
    <>
      <div className="-mx-5 mt-2">
        <List label="À confirmer">
          {all.map((line) => {
            const id = line.confirmation_id;
            const over = done.get(id);
            if (over) {
              return (
                <RowResult
                  key={id}
                  icon={over.status === "confirmed" ? <Check className="text-accent" /> : <X className="text-ink-muted" />}
                  detail={BECAME[over.status]}
                >
                  {line.summary}
                </RowResult>
              );
            }
            const note = `Proposé ${shortDay(localDay(line.created_at, timeZone), -daysBetween(localDay(line.created_at, timeZone), today))}`;
            if (line.problem !== null) {
              return (
                <RowText key={id} note={note} error={errors.get(id) ?? line.problem} action={<Open line={line} />} text={line.summary}>
                  <Retime
                    today={today}
                    busy={busy}
                    possible={line.retimable}
                    onChoose={(day, hour) => {
                      void act(async () => {
                        const outcome = await retimeCard(id, day, hour);
                        if (outcome.kind === "error") setErrors(new Map([[id, outcome.message]]));
                      });
                    }}
                  >
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={busy}
                      onClick={() => {
                        decide([line], false);
                      }}
                    >
                      Retirer
                    </Button>
                  </Retime>
                </RowText>
              );
            }
            return (
              <RowCheck
                key={id}
                checked={ticked.has(id)}
                disabled={busy}
                note={note}
                error={errors.get(id)}
                action={<Open line={line} />}
                onChange={(next) => {
                  const after = new Set(ticked);
                  if (next) after.add(id);
                  else after.delete(id);
                  setTicked(after);
                }}
              >
                {line.summary}
              </RowCheck>
            );
          })}
        </List>
        {more > 0 && <p className="px-5 pt-3 text-sm text-ink-muted">Et {more} de plus, après celles-ci.</p>}
      </div>
      <p role="status" className="sr-only">
        {decided.length > 0 &&
          `${String(decided.filter((line) => line.status === "confirmed").length)} noté sur ${String(decided.length)}`}
      </p>
      {/* Collés en bas de la feuille, marge comprise : rien ne dépasse dessous. */}
      <div className="sticky -bottom-[max(1.25rem,env(safe-area-inset-bottom))] z-10 -mx-5 -mb-[max(1.25rem,env(safe-area-inset-bottom))] flex flex-col gap-2.5 bg-raised px-5 pt-3 pb-[max(1.25rem,env(safe-area-inset-bottom))]">
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        {waiting.length === 0 ? (
          <Button onClick={onClose}>OK</Button>
        ) : (
          <div className="grid grid-cols-2 gap-2.5">
            <Button
              variant="secondary"
              disabled={busy || chosen.length === 0}
              onClick={() => {
                decide(chosen, false);
              }}
            >
              Refuser
            </Button>
            <Button
              disabled={busy || chosen.length === 0}
              onClick={() => {
                decide(chosen, true);
              }}
            >
              {chosen.length > 0 ? `Noter (${String(chosen.length)})` : "Noter"}
            </Button>
          </div>
        )}
      </div>
    </>
  );
}

/** Là où il l'a dit. */
function Open({ line }: { line: WaitingLine }) {
  const conversationId = /^conversation:(.+)$/.exec(line.origin ?? "")?.[1];
  if (conversationId === undefined) return null;
  return (
    <Link
      to="/c/$conversationId"
      params={{ conversationId }}
      aria-label={`Ouvrir la conversation : ${line.label}`}
      className={buttonVariants({ variant: "quiet", size: "icon" })}
    >
      <MessageCircle aria-hidden="true" className="text-ink-muted" />
    </Link>
  );
}

/** Un rappel dont l'heure est passée : une autre heure, aujourd'hui ou demain. Le champ s'ouvre
 * au-dessus des boutons, qui restent sur une seule ligne. */
function Retime({
  today,
  busy,
  possible,
  onChoose,
  children,
}: {
  today: string;
  busy: boolean;
  possible: boolean;
  onChoose: (day: string, hour: string) => void;
  /** « Retirer », toujours le dernier. */
  children: ReactNode;
}) {
  const [hour, setHour] = useState<string | null>(null);
  const choose = (day: string) => (
    <Button
      variant="secondary"
      size="sm"
      disabled={busy || hour === ""}
      onClick={() => {
        if (hour) onChoose(day, hour);
      }}
    >
      {day === today ? "Aujourd'hui" : "Demain"}
    </Button>
  );
  return (
    <>
      {possible && hour !== null && (
        <Input
          type="time"
          aria-label="Autre heure"
          autoFocus
          value={hour}
          onChange={(event) => {
            setHour(event.target.value);
          }}
          className="mb-2 h-12"
        />
      )}
      <div className="flex flex-wrap gap-2">
        {possible && hour === null && (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setHour("");
            }}
          >
            Autre heure
          </Button>
        )}
        {possible && hour !== null && choose(today)}
        {possible && hour !== null && choose(addDays(today, 1))}
        {children}
      </div>
    </>
  );
}
