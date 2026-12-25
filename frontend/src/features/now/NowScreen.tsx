import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useSearch } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { ApiError } from "@/api/client";
import { answerReminder, reminderPage, type ReminderDetail, type ReminderTask } from "@/api/notifications";
import { completeTask } from "@/api/planning";
import { Button, buttonVariants } from "@/components/ui/button";
import { TopBar } from "@/features/chat/layout";
import { WhyDialog } from "@/features/today/WhyDialog";
import { cn } from "@/lib/cn";
import { clockTime, duration, longDate, relativeDay } from "@/lib/format";
import { accountSettingsQuery, reminderQuery } from "@/lib/queries";

/** Temps passé proposé quand on termine ; au-delà, « Sans préciser ». */
const SPENT = [30, 60, 90, 120, 180] as const;

// Écran pour le pouce : l'action principale fait 56 px de haut, les autres 48 ou 44.
const MAIN = "h-14 w-full rounded-2xl text-md";
const SIDE = "h-12 flex-1 rounded-2xl";
const SMALL = "h-11 px-3";

/**
 * « Commence maintenant » (PR 65a) : ce qu'ouvre une notification. Une seule chose, sa date,
 * et trois réponses : « Je commence » (le rappel se tait), « Plus tard » (3 heures), « J'ai
 * fini ». Terminer ne se défait pas : rien n'est enregistré avant une seconde réponse, le
 * temps passé, qui sert de confirmation.
 */
export function NowScreen() {
  const { signal = "" } = useSearch({ from: "/app/maintenant" });
  return (
    <>
      <TopBar />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="page-enter mx-auto flex min-h-full max-w-md flex-col justify-center px-5 pt-5 pb-24">
          {/* Un écran neuf par rappel : aucune réponse au précédent ne le suit. */}
          <Arrival key={signal} id={signal} />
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

type Step = "asked" | "started" | "later" | "finished";

function Answer({ reminder }: { reminder: ReminderDetail }) {
  const queryClient = useQueryClient();
  const account = useQuery(accountSettingsQuery);
  const timeZone = account.data?.timezone;
  const [step, setStep] = useState<Step>("asked");
  const [finishing, setFinishing] = useState(false);
  const [back, setBack] = useState(false);
  const { state, task } = reminder;

  const answer = useMutation({
    mutationFn: async (next: "started" | "later") => {
      await answerReminder(reminder.id, next === "started" ? "close" : "later");
      // Relu avant d'afficher la suite : c'est le serveur qui sait si la carte revient. Un échec
      // ici laisse réessayer : répondre deux fois ne change rien.
      await queryClient.query({ ...reminderQuery(reminder.id), staleTime: 0 });
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
      return next;
    },
    onSuccess: setStep,
  });
  const finish = useMutation({
    mutationFn: ({ taskId, minutes }: { taskId: string; minutes: number | null }) => completeTask(taskId, minutes),
    onSuccess: async () => {
      setStep("finished");
      // Le devoir ou l'étape de projet suit dans son module, quelques secondes plus tard.
      await Promise.all(
        ["planning", "notifications", "academic", "projects"].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
    // Tâche supprimée entre-temps, par exemple : la relire le dira.
    onError: () => queryClient.invalidateQueries({ queryKey: reminderQuery(reminder.id).queryKey }),
  });

  if (step === "finished") return <Message title="C'est terminé. Bravo." />;
  if (state === "gone") return <Message title="Cette tâche n'existe plus.">Elle a été supprimée depuis ce rappel.</Message>;
  if (task === null) return <Message title={reminder.title}>{reminder.body}</Message>;
  if (state === "done") return <Message title="C'est déjà terminé.">{task.title}</Message>;

  if (finishing) {
    return (
      <Panel title={`Terminer « ${task.title} » ?`} moved>
        <p className="text-md text-ink-muted">
          Ça t'a pris combien de temps ? Ta réponse termine la tâche pour de bon
          {task.open_steps > 0 && `, avec ${steps(task.open_steps)}`}.
        </p>
        <div role="group" aria-label="Temps passé" className="grid grid-cols-3 gap-2">
          {[...SPENT, null].map((minutes) => (
            <Button
              key={minutes ?? "none"}
              variant="secondary"
              className="h-12 rounded-2xl px-2"
              disabled={finish.isPending}
              onClick={() => {
                finish.mutate({ taskId: task.id, minutes });
              }}
            >
              {minutes === null ? "Sans préciser" : duration(minutes)}
            </Button>
          ))}
        </div>
        <Button
          variant="quiet"
          className={SMALL}
          disabled={finish.isPending}
          onClick={() => {
            finish.reset();
            setFinishing(false);
            setBack(true);
          }}
        >
          Pas encore fini
        </Button>
        {finish.isError && <Failure />}
      </Panel>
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

  if (step === "later") {
    return (
      <Message title="D'accord, plus tard.">
        {reminder.returns_at
          ? `Ce rappel revient dans Ma journée ${timeZone ? `à ${clockTime(reminder.returns_at, timeZone)}` : "dans 3 heures"}, sans nouvelle notification.`
          : "Ce rappel expire avant 3 heures : il ne reviendra pas."}
      </Message>
    );
  }
  if (step === "started") {
    return (
      <Panel title="C'est parti." moved>
        <p className="text-md text-ink-muted [overflow-wrap:anywhere]">
          {task.title}. Ce rappel ne sonnera plus, tu peux fermer Lorakus.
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

function steps(count: number): string {
  return count === 1 ? "sa dernière étape" : `ses ${String(count)} étapes restantes`;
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

function Failure() {
  return (
    <p role="alert" className="text-sm text-danger">
      Le serveur n'a pas confirmé ta réponse. Réessaie.
    </p>
  );
}

function DayLink() {
  return (
    <Link to="/today" className={cn(buttonVariants({ variant: "quiet", size: "sm" }), SMALL)}>
      Voir ma journée
    </Link>
  );
}

/**
 * Titre puis contenu. `moved` : on y arrive en touchant un bouton qui vient de disparaître ; le
 * focus va au titre, sinon un lecteur d'écran se retrouve en haut de page sans rien entendre.
 */
function Panel({
  title,
  lead,
  moved = false,
  children,
}: {
  title: string;
  lead?: string;
  moved?: boolean;
  children?: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (moved) heading.current?.focus();
  }, [moved, title]);
  return (
    <div className={cn("flex flex-col gap-5", moved && "animate-fade-up")}>
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-semibold text-balance outline-none [overflow-wrap:anywhere]">
        {lead && (
          <>
            <span className="mb-1 block text-md font-medium tracking-normal text-accent">{lead}</span>{" "}
          </>
        )}
        {title}
      </h1>
      {children}
    </div>
  );
}

/** Plus rien à répondre : une phrase, et la sortie. */
function Message({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Panel title={title} moved>
      {children && <p className="text-md text-ink-muted [overflow-wrap:anywhere]">{children}</p>}
      <Link to="/today" className={cn(buttonVariants({ variant: "secondary" }), MAIN)}>
        Voir ma journée
      </Link>
    </Panel>
  );
}
