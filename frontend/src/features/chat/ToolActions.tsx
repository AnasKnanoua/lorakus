/**
 * Outils d'une reponse (PR 38) : une ligne discrete quand Lorakus a consulte quelque chose,
 * et une carte pour chaque action qu'il propose. Rien ne change tant que l'utilisateur n'a
 * pas confirme la carte. Une action sensible (definitive) a un bouton rouge ; si le serveur
 * l'exige, elle demande en plus la preuve d'identite. Une suppression de souvenir ou de tache
 * n'en demande plus (PR 62) : la carte est le « Es-tu sur ? ».
 *
 * Plusieurs changements dans une reponse (PR 64c) : une seule liste, un seul clic. Le serveur
 * dit lesquels (`groupable`) ; une suppression ou une action sensible garde sa carte.
 *
 * Le texte de la carte vient du serveur, ecrit par l'outil (jamais par le modele) ; il est
 * affiche en texte brut, sans Markdown ni lien.
 */
import { useQueryClient } from "@tanstack/react-query";
import { Check, CircleAlert, Clock, KeyRound, Search, TriangleAlert, X } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { reauthenticate } from "@/api/auth";
import {
  cancelCard,
  confirmCard,
  decideCards,
  type CardDecision,
  type CardOutcome,
  type CardStatus,
  type ToolAction,
} from "@/api/tools";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { List, RowCheck, RowResult } from "@/components/ui/list";

import { unticked } from "./replies";

/** La cle API a pris la place de « Mon Claude » (ADR 0047) : une phrase du serveur, pas un outil. */
const KEY_ANSWERS = "assistant.key_answers";

/**
 * Ce que Lorakus a consulte, sur une seule ligne discrete au-dessus de la reponse (comme
 * « Recherche effectuee » chez les assistants de reference) : une etiquette par outil, sans
 * doublon, dans l'ordre d'utilisation. Un echec est signale a part, en clair.
 */
export function ToolActivity({ actions }: { actions: readonly ToolAction[] }) {
  const labels: string[] = [];
  const failures: string[] = [];
  const switched: string[] = [];
  for (const action of actions) {
    if (action.kind !== "activity") {
      continue;
    }
    const label = action.label ?? "Outil";
    if (action.tool === KEY_ANSWERS) {
      switched.push(label);
      continue;
    }
    const target = action.ok === false ? failures : labels;
    if (!target.includes(label)) {
      target.push(label);
    }
  }
  if (labels.length === 0 && failures.length === 0 && switched.length === 0) {
    return null;
  }
  return (
    <div className="mb-2 flex flex-col gap-1 text-sm text-ink-muted">
      {switched.map((line) => (
        <p key={line} className="flex gap-1.5">
          <KeyRound aria-hidden="true" className="mt-0.75 size-3.5 shrink-0" />
          <span>{line}</span>
        </p>
      ))}
      {labels.length > 0 && (
        <p className="flex items-center gap-1.5">
          <Search aria-hidden="true" className="size-3.5 shrink-0" />
          <span>{joinLabels(labels)}</span>
        </p>
      )}
      {failures.map((label) => (
        <p key={label} className="flex items-center gap-1.5">
          <CircleAlert aria-hidden="true" className="size-3.5 shrink-0" />
          <span>{label} : échec</span>
        </p>
      ))}
    </div>
  );
}

/** « A consulté ton agenda », « A consulté ton agenda et ta mémoire »… : phrase lisible. */
export function joinLabels(labels: readonly string[]): string {
  const [first, ...rest] = labels;
  if (first === undefined) {
    return "";
  }
  // Les etiquettes suivantes perdent leur majuscule : elles prolongent la meme phrase.
  const tail = rest.map((label) => label.charAt(0).toLowerCase() + label.slice(1));
  if (tail.length === 0) {
    return first;
  }
  const last = tail.pop() ?? "";
  return [first, ...tail].join(", ") + " et " + last;
}

/** Cartes de confirmation de la reponse, sous le texte. */
export function ToolActions({
  actions,
  conversationId,
  saved,
}: {
  actions: readonly ToolAction[];
  conversationId: string;
  /** La reponse est finie et enregistree. Avant, aucun bouton ne repond : une carte de plus peut
   * deplacer les autres, et un appui tomberait sur une action qu'il n'a pas lue. */
  saved: boolean;
}) {
  const cards = actions.filter((action) => action.kind !== "activity");
  if (cards.length === 0) {
    return null;
  }
  const lines = cards.filter((action) => action.groupable);
  const grouped = lines.length > 1;
  const alone = grouped ? cards.filter((action) => !action.groupable) : cards;
  return (
    <div className="mt-4 flex flex-col gap-3">
      {grouped && <CardGroup lines={lines} conversationId={conversationId} saved={saved} />}
      {alone.map((action, index) => (
        <ActionCard
          key={action.confirmation_id ?? String(index)}
          action={action}
          conversationId={conversationId}
          saved={saved}
        />
      ))}
    </div>
  );
}

/** Plus grand delai accepte par setTimeout (environ 24 jours). */
const MAX_TIMEOUT_MS = 2 ** 31 - 1;

/** Dit si l'echeance d'une carte en attente est passee (minuteur, rendu pur). Chaque ligne a la
 * sienne : dans la meme liste, un ajout attend 7 jours et une modification 10 minutes (D-AR). */
function useExpired(actions: readonly ToolAction[]): (action: ToolAction) => boolean {
  const [now, setNow] = useState(0);
  const deadlines = actions.flatMap((action) =>
    (action.status ?? "pending") === "pending" && action.expires_at ? [Date.parse(action.expires_at)] : [],
  );
  const next = Math.min(...deadlines.filter((deadline) => deadline > now));
  useEffect(() => {
    if (!Number.isFinite(next)) {
      return undefined;
    }
    const delay = Math.min(Math.max(next - Date.now(), 0), MAX_TIMEOUT_MS);
    const timer = setTimeout(() => {
      setNow(Date.now());
    }, delay);
    return () => {
      clearTimeout(timer);
    };
  }, [next, now]);
  return (action) =>
    (action.status ?? "pending") === "pending" && action.expires_at != null && Date.parse(action.expires_at) <= now;
}

const DONE_TEXT: Record<Exclude<CardStatus, "pending">, string> = {
  confirmed: "Confirmé",
  cancelled: "Refusé",
  expired: "Expiré : redemande-le si besoin",
  replaced: "Remplacée par une carte plus récente : voir Ma journée",
};

/** Refuser un ajout dicte ne doit laisser aucun doute : rien n'en reste (D-AR). */
function doneText(status: Exclude<CardStatus, "pending">, label: string | null | undefined): string {
  return status === "cancelled" && label ? `Refusé : rien n'est noté pour « ${label} »` : DONE_TEXT[status];
}

function StatusIcon({ status }: { status: Exclude<CardStatus, "pending"> }) {
  if (status === "confirmed") return <Check aria-hidden="true" className="size-4 text-accent" />;
  if (status === "expired") return <Clock aria-hidden="true" className="size-4 text-ink-muted" />;
  return <X aria-hidden="true" className="size-4 text-ink-muted" />;
}

const SLEEPING = "Projets qui dorment : ";

/** Six projets proposés d'un coup portent tous le même rappel : il se lit une fois, sur le premier. */
function sayOnce(texts: readonly string[]): string[] {
  const said = new Set<string>();
  return texts.map((text) =>
    text
      .split("\n")
      .filter((line) => !line.startsWith(SLEEPING) || (!said.has(line) && said.add(line)))
      .join("\n"),
  );
}

const FAILED = "L'action a échoué. Vérifie ta connexion et réessaie.";

/** La conversation rechargee porte l'etat enregistre ; la memoire a peut-etre change. */
function useRefresh(conversationId: string): () => Promise<unknown> {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["assistant", "conversation", conversationId] }),
      queryClient.invalidateQueries({ queryKey: ["memory"] }),
      queryClient.invalidateQueries({ queryKey: ["tools"] }),
    ]);
}

/** « 2 confirmés, 1 refusé, 1 échec » : dit d'un coup par un lecteur d'ecran. */
function summary(statuses: readonly CardStatus[]): string {
  const count = (status: CardStatus) => statuses.filter((found) => found === status).length;
  const parts: [number, string, string][] = [
    [count("confirmed"), "confirmé", "confirmés"],
    [count("cancelled"), "refusé", "refusés"],
    [count("expired"), "expiré", "expirés"],
    [count("replaced"), "remplacé", "remplacés"],
    [count("pending"), "échec", "échecs"],
  ];
  return parts.flatMap(([n, one, many]) => (n > 0 ? [`${String(n)} ${n > 1 ? many : one}`] : [])).join(", ");
}

/**
 * Plusieurs changements, une seule liste (PR 64c). Tout est coche ; une ligne decochee est
 * refusee au moment de valider. Ensuite chaque ligne dit ce qu'elle est devenue ; une ligne en
 * echec reste a valider, avec sa raison.
 */
function CardGroup({
  lines,
  conversationId,
  saved,
}: {
  lines: readonly ToolAction[];
  conversationId: string;
  saved: boolean;
}) {
  const refresh = useRefresh(conversationId);
  const [left, setLeft] = useState<ReadonlySet<string>>(() => new Set(unticked));
  const [results, setResults] = useState<ReadonlyMap<string, CardDecision>>(new Map());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const expired = useExpired(lines);
  const titleId = useId();

  const texts = sayOnce(lines.map((action) => action.summary ?? ""));
  const rows = lines.map((action, index) => {
    const id = action.confirmation_id ?? "";
    const result = results.get(id);
    const known = action.status ?? "pending";
    const latest = known === "pending" ? (result?.status ?? "pending") : known;
    const status: CardStatus = latest === "pending" && expired(action) ? "expired" : latest;
    return { id, label: action.label, text: texts[index] ?? "", status, error: result?.error, ticked: !left.has(id) };
  });
  const waiting = rows.filter((row) => row.status === "pending");
  const kept = waiting.filter((row) => row.ticked).map((row) => row.id);
  const locked = busy || !saved;

  async function decide(confirm: string[]) {
    setBusy(true);
    setError(null);
    try {
      const refuse = waiting.map((row) => row.id).filter((id) => !confirm.includes(id));
      const outcome = await decideCards(confirm, refuse);
      if (outcome.kind === "error") {
        setError(outcome.message);
        return;
      }
      setResults((before) => new Map([...before, ...outcome.lines.map((line) => [line.confirmation_id, line] as const)]));
      await refresh();
    } catch {
      setError(FAILED);
      void refresh(); // peut-etre fait quand meme : seule la reponse s'est perdue
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby={titleId} className="rounded-card bg-raised">
      <h2 id={titleId} className="sr-only">
        Changements à confirmer
      </h2>
      {waiting.length > 1 && (
        <p className="px-4 pt-4 pb-1 text-sm text-ink-muted">Décoche ce que tu ne veux pas : ce sera refusé.</p>
      )}
      <List label="Changements">
        {rows.map((row) =>
          row.status === "pending" ? (
            <RowCheck
              key={row.id}
              checked={row.ticked}
              disabled={locked}
              error={row.error}
              onChange={(next) => {
                if (next) unticked.delete(row.id);
                else unticked.add(row.id);
                setLeft(new Set(unticked));
              }}
            >
              {row.text}
            </RowCheck>
          ) : (
            <RowResult key={row.id} icon={<StatusIcon status={row.status} />} detail={doneText(row.status, row.label)}>
              {row.text}
            </RowResult>
          ),
        )}
      </List>
      <p role="status" className="sr-only">
        {results.size > 0 ? summary(rows.map((row) => row.status)) : ""}
      </p>
      {waiting.length > 0 && (
        <div className="flex flex-col gap-2.5 px-4 pt-2 pb-4">
          {error && (
            <p role="alert" className="text-sm text-danger">
              {error}
            </p>
          )}
          <Button disabled={locked || kept.length === 0} onClick={() => void decide(kept)}>
            {kept.length === 0
              ? "Rien à valider"
              : `Valider ${String(kept.length)} ${kept.length > 1 ? "changements" : "changement"}`}
          </Button>
          <Button variant="secondary" disabled={locked} onClick={() => void decide([])}>
            {waiting.length > 1 ? "Tout refuser" : "Refuser"}
          </Button>
        </div>
      )}
    </section>
  );
}

function ActionCard({
  action,
  conversationId,
  saved,
}: {
  action: ToolAction;
  conversationId: string;
  saved: boolean;
}) {
  const refresh = useRefresh(conversationId);
  const [local, setLocal] = useState<CardStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsProof, setNeedsProof] = useState(false);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const id = useId();
  const sensitive = action.risk === "sensitive";
  const expired = useExpired([action]);
  const status: CardStatus = local ?? (expired(action) ? "expired" : (action.status ?? "pending"));
  const confirmationId = action.confirmation_id ?? "";
  const locked = busy || !saved;

  async function settle(outcome: CardOutcome, done: CardStatus) {
    if (outcome.kind === "done") {
      setLocal(done);
      setNeedsProof(false);
      await refresh();
    } else if (outcome.kind === "reauth") {
      setNeedsProof(true);
    } else {
      setError(outcome.message);
    }
  }

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch {
      setError(FAILED);
      void refresh();
    } finally {
      setBusy(false);
    }
  }

  function confirm() {
    void run(async () => {
      if (needsProof && !(await reauthenticate(password, code))) {
        setError("Mot de passe ou code incorrect.");
        return;
      }
      await settle(await confirmCard(confirmationId), "confirmed");
    });
  }

  function refuse() {
    void run(async () => {
      await settle(await cancelCard(confirmationId), "cancelled");
    });
  }

  const titleId = `${id}-title`;
  return (
    <section aria-labelledby={titleId} className="rounded-card bg-raised p-4.5">
      {/* Ses boutons disent déjà qu'elle attend une réponse ; « définitive » se voit, lui. */}
      <h2 id={titleId} className={sensitive ? "mb-2 flex items-center gap-2 text-sm font-medium text-danger" : "sr-only"}>
        {sensitive && <TriangleAlert aria-hidden="true" className="size-4.5" />}
        {sensitive ? "Action définitive à confirmer" : "Action à confirmer"}
      </h2>
      <p className="font-medium whitespace-pre-line [overflow-wrap:anywhere]">{action.summary}</p>

      {status === "pending" ? (
        <form
          className="mt-4 flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            confirm();
          }}
        >
          {needsProof && (
            <>
              <p className="text-sm text-ink-muted">Confirme d'abord ton identité.</p>
              <label htmlFor={`${id}-password`} className="text-sm font-medium">
                Mot de passe
              </label>
              <Input
                id={`${id}-password`}
                type="password"
                enterKeyHint="next"
                autoComplete="current-password"
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value);
                }}
              />
              <label htmlFor={`${id}-code`} className="text-sm font-medium">
                Code de double authentification
              </label>
              <Input
                id={`${id}-code`}
                inputMode="numeric"
                autoComplete="one-time-code"
                value={code}
                onChange={(event) => {
                  setCode(event.target.value);
                }}
              />
            </>
          )}
          {error && (
            <p role="alert" className="text-sm text-danger">
              {error}
            </p>
          )}
          <div className="grid grid-cols-2 gap-2.5">
            <Button variant="secondary" disabled={locked} onClick={refuse}>
              Refuser
            </Button>
            <Button type="submit" variant={sensitive ? "danger" : "primary"} disabled={locked}>
              Confirmer
            </Button>
          </div>
        </form>
      ) : (
        <p role="status" className="mt-3 flex items-center gap-2 text-sm text-ink-muted">
          <StatusIcon status={status} />
          {doneText(status, action.label)}
        </p>
      )}
    </section>
  );
}
