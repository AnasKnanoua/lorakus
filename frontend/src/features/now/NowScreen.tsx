import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate, useSearch } from "@tanstack/react-router";
import { useState } from "react";

import { ApiError } from "@/api/client";
import {
  answerReminder,
  postponeReminder,
  reminderPage,
  type Comeback,
  type ReminderDetail,
  type ReminderTask,
} from "@/api/notifications";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { TopBar } from "@/features/chat/layout";
import { WhyDialog } from "@/features/today/WhyDialog";
import { duration, longDate, relativeDay } from "@/lib/format";
import { accountSettingsQuery, reminderQuery } from "@/lib/queries";

import { comebackText } from "./comeback";
import { DayLink, Failure, Finishing, MAIN, Message, Panel, SIDE, SMALL } from "./parts";
import { WhatNext } from "./WhatNext";

/**
 * « Commence maintenant » (PR 65a) : ce qu'ouvre une notification. Une seule chose, sa date,
 * et trois réponses : « Je commence » (le rappel se tait), « Plus tard » (une nouvelle
 * notification, à l'heure que Lorakus choisit ou à une autre), « J'ai fini ». Terminer ne se défait pas : rien n'est enregistré avant une seconde réponse, le
 * temps passé, qui sert de confirmation.
 *
 * Sans rappel, le même écran répond à « Quoi faire ? » (PR 65b, WhatNext).
 */
export function NowScreen() {
  const { signal } = useSearch({ from: "/app/maintenant" });
  return (
    <>
      <TopBar />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="page-enter mx-auto flex min-h-full max-w-md flex-col justify-center px-5 pt-5 pb-24">
          {/* Un écran neuf par rappel : aucune réponse au précédent ne le suit. */}
          {signal === undefined ? <WhatNext /> : <Arrival key={signal} id={signal} />}
        </div>
      </div>
    </>
  );
}

function Arrival({ id }: { id: string }) {
  const reminder = useQuery(reminderQuery(id));
  if (reminder.isPending) {
    return (
      <p className="text-ink-faint" aria-busy="true">
        Chargement…
      </p>
    );
  }
  if (reminder.data === undefined) {
    // 404 : effacé, ou celui d'un autre compte. 422 : l'adresse ne désigne aucun rappel.
    if (reminder.error instanceof ApiError && [404, 422].includes(reminder.error.status)) {
      return <Message title="Ce rappel n'existe plus." />;
    }
    return (
      <div className="flex flex-col gap-5">
        <p role="alert" className="text-md text-danger">
          Impossible de charger ce rappel. Vérifie ta connexion.
        </p>
        <Button className={MAIN} onClick={() => void reminder.refetch()}>
          Réessayer
        </Button>
      </div>
    );
  }
  const page = reminderPage(reminder.data.url);
  // Un rappel qui a sa propre page (Révisions) n'a rien à faire ici.
  if (page) return <Navigate to={page} replace />;
  return <Answer reminder={reminder.data} />;
}

type Step = "asked" | "started" | "finished";

function Answer({ reminder }: { reminder: ReminderDetail }) {
  const queryClient = useQueryClient();
  const account = useQuery(accountSettingsQuery);
  const timeZone = account.data?.timezone;
  const [step, setStep] = useState<Step>("asked");
  const [finishing, setFinishing] = useState(false);
  const [back, setBack] = useState(false);
  const [later, setLater] = useState<Comeback | null>(null);
  const { state, task } = reminder;

  const answer = useMutation({
    mutationFn: async (next: "started" | "later") => {
      if (next === "later") setLater(await postponeReminder(reminder.id));
      else await answerReminder(reminder.id, "close");
      // Relu avant d'afficher la suite : la tâche a pu être finie ailleurs entre-temps.
      await queryClient.query({ ...reminderQuery(reminder.id), staleTime: 0 });
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
      return next;
    },
    onSuccess: (next) => {
      if (next === "started") setStep("started");
    },
  });

  if (step === "finished") return <Message title="C'est terminé. Bravo." />;
  if (state === "gone") return <Message title="Cette tâche n'existe plus.">Elle a été supprimée depuis ce rappel.</Message>;
  if (task === null) return <Message title={reminder.title}>{reminder.body}</Message>;
  if (state === "done") return <Message title="C'est déjà terminé.">{task.title}</Message>;

  if (finishing) {
    return (
      <Finishing
        task={task}
        onBack={() => {
          setFinishing(false);
          setBack(true);
        }}
        onFinished={() => {
          setStep("finished");
        }}
        // Tâche supprimée entre-temps, par exemple : la relire le dira.
        onFailed={() => queryClient.invalidateQueries({ queryKey: reminderQuery(reminder.id).queryKey })}
      />
    );
  }

  const finishButton = (main: boolean) => (
    <Button
      variant={main ? "primary" : "secondary"}
      className={main ? MAIN : SIDE}
      disabled={answer.isPending}
      onClick={() => {
        setFinishing(true);
      }}
    >
      J'ai fini
    </Button>
  );

  if (later !== null && !answer.isPending) {
    return <Postponed id={reminder.id} comeback={later} onChange={setLater} timeZone={timeZone} />;
  }
  if (step === "started") {
    return (
      <Panel title="C'est parti." moved>
        <p className="text-md text-ink-muted [overflow-wrap:anywhere]">
          {task.title}. Plus de notification pour ce rappel, tu peux fermer Lorakus.
        </p>
        {finishButton(true)}
        <DayLink />
      </Panel>
    );
  }

  const open = state === "open";
  return (
    <Panel lead={open ? "Commence maintenant" : "Toujours à faire"} title={task.title} moved={back}>
      <Due task={task} />
      {open ? (
        <div className="flex flex-col gap-2">
          <Button
            className={MAIN}
            disabled={answer.isPending}
            onClick={() => {
              answer.mutate("started");
            }}
          >
            Je commence
          </Button>
          <div className="flex gap-2">
            <Button
              variant="secondary"
              className={SIDE}
              disabled={answer.isPending}
              onClick={() => {
                answer.mutate("later");
              }}
            >
              Plus tard
            </Button>
            {finishButton(false)}
          </div>
        </div>
      ) : (
        finishButton(true)
      )}
      {answer.isError && <Failure />}
      <div className="flex flex-wrap items-center justify-center gap-1">
        {timeZone && <WhyDialog reminder={reminder} timeZone={timeZone} className={SMALL} />}
        <DayLink />
      </div>
    </Panel>
  );
}

/** « Plus tard », une fois répondu : l'heure choisie et sa raison ; une autre heure en un geste. */
function Postponed({
  id,
  comeback,
  onChange,
  timeZone,
}: {
  id: string;
  comeback: Comeback;
  onChange: (next: Comeback) => void;
  timeZone: string | undefined;
}) {
  const [hour, setHour] = useState<string | null>(null);
  const change = useMutation({
    mutationFn: (chosen: string) => postponeReminder(id, chosen),
    onSuccess: (next) => {
      onChange(next);
      setHour(null);
    },
  });
  const tooLate = change.error instanceof ApiError && change.error.status === 422;
  return (
    <Panel title="D'accord, plus tard." moved>
      <p role="status" className="text-md text-ink-muted">
        {comebackText(comeback, timeZone)}
      </p>
      {comeback.returns_at !== null &&
        (hour === null ? (
          <Button
            variant="secondary"
            className={MAIN}
            onClick={() => {
              setHour("");
            }}
          >
            Autre heure
          </Button>
        ) : (
          <form
            className="flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              change.mutate(hour);
            }}
          >
            <Input
              type="time"
              aria-label="Autre heure"
              required
              autoFocus
              value={hour}
              onChange={(event) => {
                setHour(event.target.value);
              }}
              className="h-12 flex-1 rounded-2xl"
            />
            <Button type="submit" className={SIDE} disabled={change.isPending || hour === ""}>
              Choisir
            </Button>
          </form>
        ))}
      {tooLate ? (
        <p role="alert" className="text-sm text-danger">
          Ce rappel s'arrête avant cette heure. Choisis plus tôt.
        </p>
      ) : (
        change.isError && <Failure />
      )}
      <DayLink />
    </Panel>
  );
}

/** « Pour jeudi 26 novembre, dans 3 jours. Environ 3 h. » : jours comptés par le serveur. */
function Due({ task }: { task: ReminderTask }) {
  const late = task.days_left !== null && task.days_left < 0;
  return (
    <p className="text-md text-ink-muted">
      {task.due_on !== null && task.days_left !== null && (
        <span className={late ? "text-danger" : undefined}>
          {`${late ? "En retard, c'était pour" : "Pour"} ${longDate(task.due_on)}, ${relativeDay(task.days_left)}.`}
        </span>
      )}{" "}
      {task.estimate_minutes !== null && `Environ ${duration(task.estimate_minutes)}.`}
    </p>
  );
}
