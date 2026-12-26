import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import { MessageCircle } from "lucide-react";
import { useId, useState } from "react";

import { reminderPage } from "@/api/notifications";
import { ReminderGoneError, ReminderRefusedError, cancelReminder, moveReminder, type Upcoming } from "@/api/reminders";
import { DateSheet } from "@/components/DateSheet";
import { Button, buttonVariants } from "@/components/ui/button";
import { Choice, Choices } from "@/components/ui/choice";
import { Card, Group, List, Row, RowLink, RowOpen } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Placeholder } from "@/components/ui/placeholder";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { longDate } from "@/lib/format";
import { upcomingQuery } from "@/lib/queries";

/**
 * Rappels : ce qui va sonner, le plus proche d'abord. Toucher un rappel change son moment ou le
 * supprime. Ici on n'en crée pas : on le demande à Lorakus. Un rappel déjà parti est dans Ma journée.
 */
export function RemindersScreen() {
  const reminders = useQuery(upcomingQuery);
  const [shown, setShown] = useState<Upcoming | null>(null);
  const close = () => {
    setShown(null);
  };
  const { data } = reminders;
  return (
    <>
      <TopBar back={false} />
      <Page title="Rappels">
        {data ? (
          <>
            {data.notice !== null && (
              <Card className="flex items-center gap-3">
                <p className="min-w-0 flex-1">{data.notice}</p>
                <Link to="/notifications" className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "shrink-0")}>
                  Activer
                </Link>
              </Card>
            )}
            {data.upcoming.length === 0 && <p className="px-4 text-ink-muted">Rien à venir.</p>}
            <List label="À venir">
              {data.upcoming.map((reminder) => (
                <RowOpen
                  key={reminder.id}
                  detail={reminder.when}
                  onClick={() => {
                    setShown(reminder);
                  }}
                >
                  {reminder.text}
                </RowOpen>
              ))}
              <RowLink to="/nouvelle" badge={{ kind: "accent", icon: MessageCircle }}>
                Demander un rappel
              </RowLink>
            </List>
            {data.recurring.length > 0 && (
              <Group title="Réguliers">
                <List label="Réguliers">
                  {data.recurring.map(({ key, text, when, url }) => {
                    const page = reminderPage(url);
                    return page === null ? (
                      <Row key={key} title={text} detail={when} />
                    ) : (
                      <RowLink key={key} to={page as NonNullable<LinkProps["to"]>} detail={when}>
                        {text}
                      </RowLink>
                    );
                  })}
                </List>
              </Group>
            )}
          </>
        ) : reminders.isError ? (
          <Card>
            <p role="alert">Tes rappels n'ont pas pu être lus. Vérifie ta connexion.</p>
            <Button
              variant="secondary"
              className="mt-4 w-full"
              disabled={reminders.isFetching}
              onClick={() => void reminders.refetch()}
            >
              Réessayer
            </Button>
          </Card>
        ) : (
          <Placeholder className="h-80" />
        )}
        <SheetFor value={shown} onClose={close}>
          {(reminder) => <Change reminder={reminder} onDone={close} />}
        </SheetFor>
      </Page>
    </>
  );
}

/** Un rappel : son jour et son heure, changés sur place, ou le supprimer. */
function Change({ reminder, onDone }: { reminder: Upcoming; onDone: () => void }) {
  const queryClient = useQueryClient();
  const hourId = useId();
  const [date, setDate] = useState(reminder.date);
  const [time, setTime] = useState(reminder.time);
  const [dating, setDating] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [gone, setGone] = useState(false);
  const reread = () => queryClient.invalidateQueries({ queryKey: upcomingQuery.queryKey });
  const move = useMutation({
    mutationFn: () => moveReminder(reminder.id, date, time),
    onSuccess: async () => {
      onDone();
      await reread(); // un nouvel identifiant, et peut-être une autre place dans la liste
    },
    onError: (error) => {
      if (!(error instanceof ReminderGoneError)) return;
      setGone(true);
      void reread();
    },
  });

  if (gone) {
    return (
      <Sheet title={reminder.text}>
        <p role="alert" className="mt-3 text-ink-muted">
          Ce rappel est déjà parti, ou supprimé.
        </p>
        <Button className="mt-6 w-full" onClick={onDone}>
          OK
        </Button>
      </Sheet>
    );
  }
  return (
    <Sheet title={reminder.text}>
      <form
        aria-label="Changer le moment"
        className="mt-5 flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          move.mutate();
        }}
      >
        <Choices>
          <Choice
            label="Jour"
            value={longDate(date)}
            onPress={() => {
              setDating(true);
            }}
          />
          <div className="relative flex min-h-13.5 items-center gap-3 border-t-2 border-raised pl-4">
            <label htmlFor={hourId} className="flex min-h-13 flex-1 items-center text-ink-muted">
              Heure
            </label>
            {/* L'horloge du téléphone : le meilleur choix d'heure qui soit. */}
            <input
              id={hourId}
              type="time"
              required
              enterKeyHint="done"
              value={time}
              className="h-13 w-30 bg-transparent pr-3 text-right [&::-webkit-date-and-time-value]:text-right text-base font-medium text-ink outline-none focus-visible:shadow-[inset_0_0_0_2px_var(--accent)]"
              onChange={(event) => {
                setTime(event.target.value);
              }}
            />
          </div>
        </Choices>
        {move.isError && (
          <p role="alert" className="text-sm text-danger">
            {move.error instanceof ReminderRefusedError ? move.error.message : "Ça n'a pas marché. Réessaie."}
          </p>
        )}
        <Button
          type="submit"
          className="w-full"
          disabled={move.isPending || time === "" || (date === reminder.date && time === reminder.time)}
        >
          Changer
        </Button>
      </form>
      <Button
        variant="danger-quiet"
        className="mt-2.5 w-full"
        onClick={() => {
          setRemoving(true);
        }}
      >
        Supprimer
      </Button>
      <DateSheet
        open={dating}
        value={date}
        onOpenChange={setDating}
        onPick={(iso) => {
          setDate(iso);
          setDating(false);
        }}
      />
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title={`Supprimer « ${reminder.text} » ?`}
        description="Lorakus ne te le rappellera pas."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          try {
            await cancelReminder(reminder.id);
            onDone();
          } catch (error) {
            if (!(error instanceof ReminderGoneError)) throw error;
            setRemoving(false);
            setGone(true);
          }
          void reread();
        }}
      />
    </Sheet>
  );
}
