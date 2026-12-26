import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { CalendarsDisabledError, removeSubscription, syncSubscription, type Subscription } from "@/api/calendars";
import { EnableModule } from "@/components/EnableModule";
import { Button } from "@/components/ui/button";
import { List, RowOpen } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { subscriptionsQuery } from "@/lib/queries";

/** « à l'instant », « il y a 5 min », « il y a 2 h », « il y a 3 jours ». */
export function ago(iso: string, now: Date = new Date()): string {
  const minutes = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 60_000));
  if (minutes < 1) return "à l'instant";
  if (minutes < 60) return `il y a ${String(minutes)} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `il y a ${String(hours)} h`;
  const days = Math.round(hours / 24);
  return `il y a ${String(days)} jour${days > 1 ? "s" : ""}`;
}

/** Une ligne dit une chose : est-ce que ça marche. */
function stateOf(s: Subscription): string {
  if (s.status === "pending") return "Première lecture en cours";
  if (s.status === "error") return "Ne se met plus à jour";
  return s.last_success_at ? `Lu ${ago(s.last_success_at)}` : "Pas encore lu";
}

/**
 * Page « Calendriers » (PR 45, D-AC) : abonnements ICS en lecture, une ligne chacun, le détail dans
 * une feuille. « Calendrier », le bouton de la page, en ajoute un (AddCalendar). L'adresse secrète
 * n'est saisie qu'une fois ; ensuite, seul son domaine s'affiche.
 */
export function CalendarsScreen() {
  const list = useQuery(subscriptionsQuery);
  const [shown, setShown] = useState<string | null>(null);
  const open = list.data?.find((s) => s.id === shown) ?? null;
  const close = () => {
    setShown(null);
  };
  return (
    <>
      <TopBar back={false} />
      <Page title="Calendriers">
        {list.error instanceof CalendarsDisabledError ? (
          <EnableModule
            id="calendars"
            title="Active les calendriers"
            help="Lorakus lira les calendriers que tu ajoutes, environ toutes les 30 minutes."
          />
        ) : list.isPending ? (
          <p className="text-ink-muted" aria-busy="true">
            Chargement…
          </p>
        ) : list.isError ? (
          <p role="alert" className="text-danger">
            Impossible de charger tes calendriers. Réessaie dans un instant.
          </p>
        ) : list.data.length === 0 ? (
          <p className="px-4 text-ink-muted">Aucun calendrier. Ajoute ton emploi du temps : Lorakus en tiendra compte.</p>
        ) : (
          <List label="Mes calendriers">
            {list.data.map((s) => (
              <RowOpen
                key={s.id}
                detail={stateOf(s)}
                late={s.status === "error"}
                onClick={() => {
                  setShown(s.id);
                }}
              >
                {s.name}
              </RowOpen>
            ))}
          </List>
        )}
        <SheetFor value={open} onClose={close}>
          {(calendar) => <CalendarSheet calendar={calendar} onDone={close} />}
        </SheetFor>
      </Page>
    </>
  );
}

function CalendarSheet({ calendar, onDone }: { calendar: Subscription; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [removing, setRemoving] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["calendars"] });
  const sync = useMutation({
    mutationFn: () => syncSubscription(calendar.id),
    onSuccess: async () => {
      onDone();
      await refresh();
    },
  });
  const count = calendar.entries_count;
  return (
    <Sheet title={calendar.name}>
      <p className="mt-1.5 text-ink-muted [overflow-wrap:anywhere]">{calendar.hint}</p>
      <p className="mt-1 text-ink-muted">
        {String(count)} créneau{count > 1 ? "x" : ""}.{calendar.status !== "error" && ` ${stateOf(calendar)}.`}
      </p>
      {calendar.status === "error" && (
        <p className="mt-3 text-danger">
          {calendar.error} Si son adresse a changé, supprime-le, puis ajoute-le de nouveau.
        </p>
      )}
      {calendar.truncated && <p className="mt-3 text-ink-muted">Trop d'événements : seuls les premiers sont gardés.</p>}
      <Button
        className="mt-5 w-full"
        disabled={sync.isPending || calendar.status === "pending"}
        onClick={() => {
          sync.mutate();
        }}
      >
        Mettre à jour
      </Button>
      <Button
        variant="danger-quiet"
        className="mt-2.5 w-full"
        onClick={() => {
          setRemoving(true);
        }}
      >
        Supprimer
      </Button>
      {sync.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          La mise à jour n'a pas été lancée. Réessaie.
        </p>
      )}
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Supprimer « ${calendar.name} » ?`}
        description="Ses événements quittent l'agenda de Lorakus. Ton calendrier d'origine n'est pas touché."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await removeSubscription(calendar.id);
          onDone();
          void refresh(); // les deux feuilles partent ensemble
        }}
      />
    </Sheet>
  );
}
