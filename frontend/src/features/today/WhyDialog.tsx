import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { CircleHelp } from "lucide-react";
import { useState, type ReactNode } from "react";

import { explainReminder, type Reminder, type ReminderWhy } from "@/api/notifications";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";

/** Où en est une cause, en clair (raison enregistrée par le serveur). */
const OUTCOMES: Record<string, string> = {
  level1_pending: "La carte attend d'être vue : une notification ne partira qu'après 24 heures sans réponse.",
  level1_pending_high: "L'échéance approche : une notification partira après 3 heures sans réponse.",
  ceiling: "Dix notifications aujourd'hui : plus rien avant demain, quelle que soit l'urgence.",
  critical: "Rappel critique : une notification est partie tout de suite ; il n'y en aura pas d'autre.",
  ignored_3h: "Une notification est partie ; il n'y en aura pas d'autre.",
  seen: "Tu as vu la carte : aucune notification ne suivra.",
  closed: "Tu as fermé la carte : aucune notification ne suivra.",
  postponed: "Tu l'as repoussée : si une notification a été annoncée, elle partira à cette heure.",
  postponed_over: "Tu l'as repoussée : ce rappel s'arrête avant de pouvoir revenir.",
  postponed_no_device: "Tu l'as repoussée : elle revient sans notification, car aucun appareil n'en reçoit.",
  postponed_sensitive: "Tu l'as repoussée : elle revient sans notification, car c'est une donnée sensible.",
  postponed_full: "Tu l'as repoussée : elle revient sans notification, car celles du jour sont prises.",
  answered: "Tu as répondu après l'avoir repoussée : la notification annoncée est annulée.",
  postponed_due: "La nouvelle notification est partie ; il n'y en aura pas d'autre, sauf si tu touches encore « Plus tard ».",
  escalated: "Une notification est partie ; il n'y en aura pas d'autre.",
  ignored_24h: "Une notification est partie ; il n'y en aura pas d'autre.",
  budget: "Trois notifications aujourd'hui : plus aucune avant demain, sauf urgence critique ou rappel que tu as demandé.",
  planned: "La notification est partie à l'heure prévue ; il n'y en aura pas d'autre pour cette heure.",
  too_late: "L'heure était passée depuis plus de 10 minutes : la notification n'est pas partie.",
  same_task: "Un autre rappel de cette tâche part au même moment : un seul suffit.",
  planned_today: "Ta journée prévoit déjà ces révisions : la notification part à leur heure.",
  started: "Tu as commencé cette tâche : aucune notification ne suivra.",
  starts_ceiling: "Dix débuts de tâche annoncés aujourd'hui : plus d'autre avant demain.",
  free_time: "La notification est partie ; il n'y en aura pas d'autre pour cette tâche aujourd'hui.",
  invites_ceiling: "Trois propositions aujourd'hui : plus d'autre avant demain.",
  invites_off: "Tu as coupé les notifications pendant ton temps libre.",
  other_reminder: "Un autre rappel part au même moment : celui-ci attend.",
  day_given: "Tu as donné ta journée : ce sont ses heures qui comptent.",
  refused: "Tu as dit « Pas aujourd'hui » : plus de proposition avant demain.",
  not_now: "Tu n'étais plus libre, ou autre chose passait avant : la notification n'est pas partie.",
  starts_off: "Tu as coupé les notifications au début des tâches.",
  day_changed: "Ta journée a changé : cette heure ne tient plus.",
  slot_taken: "Ton agenda est pris à cette heure.",
  chosen_time: "Une notification est partie à l'heure que tu as choisie ; il n'y en aura pas d'autre aujourd'hui.",
  session_done: "Tu as noté la session faite : plus de rappel aujourd'hui.",
  reminder_off: "Tu as arrêté ce rappel, ou retiré ce jour.",
  no_device: "Aucun appareil ne reçoit les notifications : la carte suffit.",
  sensitive: "Donnée sensible : elle reste dans l'application, jamais en notification.",
  expired: "L'échéance est passée.",
  subject_gone: "La tâche est terminée ou supprimée.",
  no_longer_due: "La tâche est commencée, terminée, ou n'est plus à rendre dans les 3 jours.",
  deadline_moved: "Tu as changé l'échéance : ce rappel valait pour l'ancienne date.",
  module_disabled: "Le module qui l'avait signalée est désactivé.",
};

const DECISIONS: Record<string, string> = {
  new: "carte ajoutée à Ma journée",
  ignored_24h: "carte non vue pendant 24 heures",
  ignored_3h: "carte non vue pendant 3 heures, échéance proche",
  postponed_due: "après « Plus tard », à l'heure annoncée",
  chosen_time: "à l'heure que tu as choisie, sans attendre 24 heures",
  planned: "à l'heure prévue dans ta journée",
  free_time: "pendant ton temps libre",
  critical: "rappel critique : échéance dépassée ou plus assez de temps libre avant elle",
  test: "notification de test demandée",
};

/** Jour et heure dans le fuseau du COMPTE (comme le reste de Ma journée), pas de l'appareil. */
function at(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("fr-FR", { weekday: "long", hour: "2-digit", minute: "2-digit", timeZone }).format(
    new Date(iso),
  );
}

function plural(count: number, one: string, many: string): string {
  return `${String(count)} ${count > 1 ? many : one}`;
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-5">
      <h3 className="text-sm font-medium text-ink-muted">{title}</h3>
      <div className="mt-2 text-base">{children}</div>
    </section>
  );
}

function WhyBody({ why, timeZone }: { why: ReminderWhy; timeZone: string }) {
  return (
    <>
      <Block title="Règle">
        <p className="[overflow-wrap:anywhere]">{why.rule}</p>
      </Block>
      <Block title="Ce qui a été lu">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {why.facts.map((fact) => (
            <div key={fact.label} className="contents">
              <dt className="text-ink-muted">{fact.label}</dt>
              <dd className="[overflow-wrap:anywhere]">
                {fact.value}
                <span className="text-sm text-ink-muted">
                  {" "}
                  · {fact.source}
                  {fact.measured ? "" : ", estimé"}
                </span>
              </dd>
            </div>
          ))}
        </dl>
      </Block>
      <Block title="Décisions">
        <ul className="flex flex-col gap-1">
          {why.interventions.map((step) => (
            <li key={step.at + String(step.level)}>
              <span className="first-letter:uppercase">{at(step.at, timeZone)}</span>
              {" : "}
              {step.channel === "app"
                ? "carte dans Ma journée"
                : `notification, reçue par ${plural(step.delivered, "appareil", "appareils")}`}
              <span className="text-ink-muted"> ({DECISIONS[step.reason] ?? step.reason})</span>
            </li>
          ))}
        </ul>
        {why.outcome && OUTCOMES[why.outcome] && <p className="mt-2 text-sm text-ink-muted">{OUTCOMES[why.outcome]}</p>}
      </Block>
      <p className="mt-5 text-xs text-ink-muted">Calculé par des règles : aucun modèle de langage n'a décidé de ce rappel.</p>
    </>
  );
}

export function WhyContent({ id, timeZone }: { id: string; timeZone: string }) {
  const why = useQuery({ queryKey: ["notifications", "why", id], queryFn: () => explainReminder(id) });
  if (why.isPending) return <p className="mt-4 text-ink-muted">Chargement…</p>;
  if (why.isError) {
    return (
      <p role="alert" className="mt-4 text-sm text-danger">
        L'explication n'a pas pu être chargée. Réessaie plus tard.
      </p>
    );
  }
  return <WhyBody why={why.data} timeZone={timeZone} />;
}

/** « Pourquoi ? » d'un rappel, sur « Commence maintenant » (Ma journée le dit dans la feuille du rappel). */
export function WhyDialog({
  reminder,
  timeZone,
  className,
}: {
  reminder: Pick<Reminder, "id" | "title">;
  timeZone: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <Button variant="quiet" size="sm" className={className} aria-label={`Pourquoi ce rappel : ${reminder.title} ?`}>
          <CircleHelp aria-hidden="true" />
          Pourquoi ?
        </Button>
      </Dialog.Trigger>
      <Sheet title="Pourquoi ce rappel ?" description={reminder.title}>
        <WhyContent id={reminder.id} timeZone={timeZone} />
      </Sheet>
    </Dialog.Root>
  );
}
