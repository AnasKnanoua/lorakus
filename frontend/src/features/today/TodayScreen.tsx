import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Sparkles } from "lucide-react";
import { useState, type ReactNode } from "react";

import { clearDay, type DayFrame, type PlannedTask, type Today } from "@/api/planning";
import { Button } from "@/components/ui/button";
import { Group, List, type Kind } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Sheet } from "@/components/ui/sheet";
import { usePlace } from "@/features/capture/place";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { useStartConversation } from "@/features/chat/startConversation";
import { cn } from "@/lib/cn";
import { clockTime, duration, longDate, relativeDay } from "@/lib/format";
import { todayQuery } from "@/lib/queries";

import { blocks, elapsed, names, splitDay, type Moment } from "./moments";
import { Reminders } from "./Reminders";
import { TaskSheet, type OpenTask } from "./TaskSheet";

/** Premier message envoyé par « Organiser ». */
export const ORGANISE_MESSAGE = "Organise ma journée.";

/**
 * Ma journée (PR 47 et 49, D-AC) : ce qui se passe maintenant, les retards en une ligne, puis la
 * suite dans l'ordre des heures, agenda et travail proposé mêlés. Le reste est replié. Le plan
 * est une proposition du serveur, recalculée à chaque lecture et jamais écrite dans l'agenda ;
 * sans horaires donnés, il en choisit (`frame.proposed`, D-AD) et sa phrase (`note`) le dit.
 * Jour, heures et retards viennent du serveur (fuseau du compte).
 */
export function TodayScreen() {
  const today = useQuery(todayQuery);
  const day = today.data && longDate(today.data.day);
  return (
    <>
      <TopBar />
      <Page title="Ma journée" lead={day ? day.charAt(0).toUpperCase() + day.slice(1) : " "}>
        {today.isPending ? (
          <p className="text-ink-muted" aria-busy="true">
            Chargement…
          </p>
        ) : today.isError ? (
          <p role="alert" className="text-danger">
            Impossible de charger ta journée. Réessaie dans un instant.
          </p>
        ) : (
          <Day data={today.data} />
        )}
      </Page>
    </>
  );
}

function Day({ data }: { data: Today }) {
  const [open, setOpen] = useState<OpenTask | null>(null);
  const { past, live, next } = splitDay(data);
  const allDay = data.agenda.filter((e) => e.all_day);
  const planned = new Set(data.plan.map((b) => b.task.id));
  const late = data.overdue.filter((t) => !planned.has(t.id)); // les autres sont déjà dans la suite
  const line = (m: Moment) => (
    <MomentLine key={`${m.kind}-${m.start}-${titleOf(m)}`} moment={m} timeZone={data.timezone} onOpen={setOpen} />
  );
  return (
    <>
      <Reminders timeZone={data.timezone} />
      {(live !== undefined || late.length > 0 || data.warning !== null) && (
        <div className="flex flex-col gap-3">
          {live && <Live moment={live} data={data} onOpen={setOpen} />}
          {data.warning && <p className="rounded-card bg-danger-soft px-4.5 py-3.5 text-danger">{data.warning}</p>}
          {late.length > 0 && <Late tasks={late} onOpen={setOpen} />}
        </div>
      )}
      <Group title={live ? "Ensuite" : "Aujourd'hui"} help={<Frame data={data} />}>
        {next.length + allDay.length > 0 ? (
          <List label="La suite de la journée">
            {allDay.map((entry) => (
              <Line key={entry.title} title={entry.title} time="journée" kind="plain" />
            ))}
            {next.map(line)}
          </List>
        ) : (
          <p className="px-4 text-ink-muted">
            {past.length > 0 || live ? "Plus rien de prévu aujourd'hui." : "Rien de prévu aujourd'hui."}
          </p>
        )}
      </Group>
      {data.tomorrow && data.tomorrow.plan.length > 0 && (
        <Group title="Demain">
          <List label="Demain">{blocks(data.tomorrow.plan).map(line)}</List>
        </Group>
      )}
      {past.length + data.unplanned.length + data.upcoming.length > 0 && (
        <div className="flex flex-col gap-3">
          <Fold title="Déjà passé" count={past.length}>
            {past.map(line)}
          </Fold>
          <Fold
            title="À finir un autre jour"
            count={data.unplanned.length}
            help="Ça ne tient pas aujourd'hui. Lorakus le reproposera, tu n'as rien à faire."
          >
            {data.unplanned.map(({ task, minutes }) => (
              <TaskLine key={task.id} task={task} detail={`reste ${duration(minutes)}`} onOpen={setOpen} />
            ))}
          </Fold>
          <Fold title="7 prochains jours" count={data.upcoming.length}>
            {data.upcoming.map((task) => (
              <TaskLine key={task.id} task={task} time={dueSoon(task)} onOpen={setOpen} />
            ))}
          </Fold>
        </div>
      )}
      <Organise />
      <TaskSheet
        open={open}
        onClose={() => {
          setOpen(null);
        }}
      />
    </>
  );
}

function titleOf(m: Moment): string {
  return m.kind === "event" ? m.entry.title : m.kind === "break" ? m.pause.label : names(m.block.task).title;
}

/** Tâche d'un cours, d'un projet, ou à soi : sa couleur, la même que dans Mes choses. */
function kindOf(task: PlannedTask): Kind {
  return task.module === "academic" ? "course" : task.module === "projects" ? "project" : "plain";
}

const RINGS: Record<string, string> = {
  course: "border-kind-course",
  project: "border-kind-project",
  plain: "border-kind-plain",
};

function dueSoon(task: PlannedTask): string {
  return task.days_left === null ? "" : relativeDay(task.days_left);
}

const LINE =
  "relative flex min-h-15.5 items-center before:absolute before:inset-x-0 before:left-13 before:top-0 before:h-px before:bg-line first:before:hidden";

function Time({ children }: { children: string }) {
  return <span className="shrink-0 pr-4 pl-3 text-sm text-ink-muted tabular-nums">{children}</span>;
}

/** Un créneau ou une pause : un trait à gauche, rien à toucher. */
function Line({ title, detail, time, kind }: { title: string; detail?: string | null; time: string; kind: "accent" | "plain" }) {
  return (
    <li className={LINE}>
      <span
        aria-hidden="true"
        className={cn("mr-5.5 ml-6 h-8.5 w-[5px] shrink-0 rounded-full", kind === "accent" ? "bg-accent" : "bg-kind-plain")}
      />
      <span className="min-w-0 flex-1 py-2.5">
        <span className="block font-medium [overflow-wrap:anywhere]">{title}</span>{" "}
        {detail && <span className="block text-sm text-ink-muted [overflow-wrap:anywhere]">{detail}</span>}
      </span>{" "}
      <Time>{time}</Time>
    </li>
  );
}

/** Une tâche : le rond la termine (après une question), le texte dit ce qu'on en sait. */
function TaskLine({
  task,
  detail,
  time,
  onOpen,
}: {
  task: PlannedTask;
  detail?: string;
  time?: string;
  onOpen: (open: OpenTask) => void;
}) {
  const { title, course } = names(task);
  const about = [course, detail].filter(Boolean).join(" · ");
  return (
    <li className={LINE}>
      <button
        type="button"
        aria-label={`Terminer ${title}`}
        className="grid w-13 shrink-0 place-items-center self-stretch focus-visible:-outline-offset-3"
        onClick={() => {
          onOpen({ task, finishing: true });
        }}
      >
        <span aria-hidden="true" className={cn("size-6.5 rounded-full border-2", RINGS[kindOf(task)])} />
      </button>
      <button
        type="button"
        className="flex min-h-15.5 min-w-0 flex-1 items-center text-left focus-visible:-outline-offset-3"
        onClick={() => {
          onOpen({ task, finishing: false });
        }}
      >
        <span className="min-w-0 flex-1 py-2.5">
          <span className="block font-medium [overflow-wrap:anywhere]">{title}</span>{" "}
          {(about !== "" || task.overdue) && (
            <span className="block text-sm text-ink-muted">
              {about}
              {about !== "" && task.overdue && " · "}
              {task.overdue && <span className="text-danger">en retard</span>}
            </span>
          )}
        </span>{" "}
        {time && <Time>{time}</Time>}
      </button>
    </li>
  );
}

function MomentLine({
  moment,
  timeZone,
  onOpen,
}: {
  moment: Moment;
  timeZone: string;
  onOpen: (open: OpenTask) => void;
}) {
  const time = clockTime(moment.start, timeZone);
  if (moment.kind === "event") {
    return <Line title={moment.entry.title} detail={moment.entry.location} time={time} kind="accent" />;
  }
  if (moment.kind === "break") return <Line title={moment.pause.label} time={time} kind="plain" />;
  const { task, minutes } = moment.block;
  return (
    <TaskLine
      task={task}
      detail={`${duration(minutes)}${task.estimate_minutes === null ? " supposée" : ""}`}
      time={time}
      onOpen={onOpen}
    />
  );
}

/** Maintenant : le seul bloc de couleur de la page. Un travail proposé se termine d'ici. */
function Live({ moment, data, onOpen }: { moment: Moment; data: Today; onOpen: (open: OpenTask) => void }) {
  const task = moment.kind === "block" ? moment.block.task : undefined;
  return (
    <section
      aria-label="Maintenant"
      className={cn(
        "rounded-[1.75rem] p-5 text-kind-ink",
        task && kindOf(task) === "course" ? "bg-kind-course" : moment.kind === "break" ? "bg-kind-plain" : "bg-kind-project",
      )}
    >
      <p className="font-medium">
        {task ? "Proposé jusqu'à" : "Jusqu'à"} {clockTime(moment.end, data.timezone)}
      </p>
      <h2 className="mt-1 text-lg font-bold text-balance [overflow-wrap:anywhere]">{titleOf(moment)}</h2>
      {moment.kind === "event" && moment.entry.location && <p className="font-medium">{moment.entry.location}</p>}
      {task ? (
        <button
          type="button"
          className="mt-4 h-12 w-full rounded-full bg-kind-ink font-semibold text-ink dark:text-accent"
          onClick={() => {
            onOpen({ task, finishing: true });
          }}
        >
          J'ai fini
        </button>
      ) : (
        <div aria-hidden="true" className="mt-4 h-1.5 overflow-hidden rounded-full bg-[rgb(127_127_127/0.45)]">
          <div
            className="h-full bg-kind-ink"
            style={{ width: `${String(Math.round(elapsed(moment, data.generated_at) * 100))}%` }}
          />
        </div>
      )}
    </section>
  );
}

/** Les retards que le plan ne replace pas aujourd'hui : une ligne, la liste derrière. */
function Late({ tasks, onOpen }: { tasks: PlannedTask[]; onOpen: (open: OpenTask) => void }) {
  const [shown, setShown] = useState(false);
  return (
    <Dialog.Root open={shown} onOpenChange={setShown}>
      <Dialog.Trigger className="flex min-h-13.5 w-full items-center rounded-card bg-danger-soft pr-3.5 pl-4.5 font-semibold text-danger">
        <span className="flex-1 text-left">{tasks.length} en retard</span>
        <ChevronRight aria-hidden="true" className="size-6" />
      </Dialog.Trigger>
      <Sheet title="En retard">
        <div className="-mx-4 mt-2">
          <List label="En retard">
            {tasks.map((task) => (
              <TaskLine
                key={task.id}
                task={{ ...task, overdue: false }} // le titre le dit déjà
                time={dueSoon(task)}
                onOpen={({ finishing }) => {
                  setShown(false);
                  onOpen({ task, finishing });
                }}
              />
            ))}
          </List>
        </div>
      </Sheet>
    </Dialog.Root>
  );
}

/** Ce qui ne presse pas : une ligne et un nombre, ouvert d'un appui. */
function Fold({ title, count, help, children }: { title: string; count: number; help?: string; children: ReactNode }) {
  if (count === 0) return null;
  return (
    <details className="group overflow-hidden rounded-card bg-raised">
      <summary className="flex min-h-15 cursor-pointer list-none items-center gap-2 px-4 font-medium focus-visible:-outline-offset-3 [&::-webkit-details-marker]:hidden">
        <span className="flex-1">{title}</span> <span className="text-sm text-ink-muted tabular-nums">{count}</span>
        <ChevronDown aria-hidden="true" className="size-5 text-ink-muted transition-transform group-open:rotate-180" />
      </summary>
      {help && <p className="px-4 pb-2 text-sm text-ink-muted">{help}</p>}
      <ul aria-label={title} className="border-t border-line">
        {children}
      </ul>
    </details>
  );
}

/**
 * Le cadre du jour (PR 49), sous la liste : ce que tu as dit à Lorakus de ta journée, sinon ce
 * qu'il te propose (D-AD). Une plage proposée n'est enregistrée nulle part : rien à effacer.
 */
function Frame({ data }: { data: Today }) {
  const queryClient = useQueryClient();
  const [clearing, setClearing] = useState(false);
  const frame = data.frame;
  return (
    <>
      <p>{data.note ?? frameText(frame, data)}</p>
      {frame !== null && !frame.proposed && (
        <Button
          variant="quiet"
          size="sm"
          className="-ml-4 text-accent"
          onClick={() => {
            setClearing(true);
          }}
        >
          Effacer mes horaires
        </Button>
      )}
      <ConfirmDialog
        open={clearing}
        onOpenChange={setClearing}
        tone="plain"
        title="Effacer tes horaires d'aujourd'hui ?"
        description="Ils seront oubliés : Lorakus t'en proposera d'autres."
        confirmLabel="Effacer"
        failure="Impossible d'effacer tes horaires. Réessaie."
        onConfirm={async () => {
          await clearDay(data.day);
          await queryClient.invalidateQueries({ queryKey: ["planning"] });
        }}
      />
    </>
  );
}

function frameText(frame: DayFrame | null, data: Today): string {
  if (frame === null) return "Rien n'est proposé aujourd'hui.";
  // Un jour sans travail n'a pas d'horaires (contrainte du serveur).
  if (frame.starts_at == null || frame.ends_at == null) return "Pas de travail aujourd'hui : rien n'est proposé.";
  const start = clockTime(frame.starts_at, data.timezone);
  const end = clockTime(frame.ends_at, data.timezone);
  // Une plage qui passe minuit finit « demain » par rapport au jour affiché.
  const endDay = new Intl.DateTimeFormat("en-CA", { timeZone: data.timezone }).format(new Date(frame.ends_at));
  return `Travail de ${start} à ${end}${endDay > data.day ? " (le lendemain)" : ""}.`;
}

/** « Organiser » reste en bas de l'écran, à côté de « Noter » s'il est à sa place d'origine. */
function Organise() {
  const conversation = useStartConversation();
  const place = usePlace();
  const beside = place.up < 0.12;
  return (
    // Remonte sur la marge du bas de la page : la barre finit à 16 px du bord, comme « Noter ».
    <div
      className={cn(
        "pointer-events-none sticky bottom-0 -mx-4 mt-auto -mb-28 bg-linear-to-t from-background from-60% to-transparent px-4 pt-8 pb-4",
        beside && (place.left ? "max-xl:pl-[9rem]" : "max-xl:pr-[9rem]"),
      )}
    >
      {conversation.error && (
        <p role="alert" className="pb-2 text-sm text-danger">
          La conversation n'a pas pu être créée. Vérifie ta connexion, puis réessaie.
        </p>
      )}
      <Button
        className="pointer-events-auto h-14.5 w-full"
        disabled={conversation.busy}
        onClick={() => void conversation.start(ORGANISE_MESSAGE)}
      >
        <Sparkles aria-hidden="true" />
        Organiser
      </Button>
    </div>
  );
}
