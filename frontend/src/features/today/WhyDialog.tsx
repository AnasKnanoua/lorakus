import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { CircleHelp, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import { explainReminder, type Reminder, type ReminderWhy } from "@/api/notifications";
import { Button } from "@/components/ui/button";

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
      <h3 className="text-sm font-medium text-ink-faint">{title}</h3>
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
              <dt className="text-ink-faint">{fact.label}</dt>
              <dd className="[overflow-wrap:anywhere]">
                {fact.value}
                <span className="text-sm text-ink-faint">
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
              <span className="text-ink-faint"> ({DECISIONS[step.reason] ?? step.reason})</span>
            </li>
          ))}
        </ul>
        {why.outcome && OUTCOMES[why.outcome] && <p className="mt-2 text-sm text-ink-muted">{OUTCOMES[why.outcome]}</p>}
      </Block>
      <p className="mt-5 text-xs text-ink-faint">Calculé par des règles : aucun modèle de langage n'a décidé de ce rappel.</p>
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
      <Dialog.Portal>
        <Dialog.Overlay className="scrim fixed inset-0 z-40 bg-[var(--scrim)] backdrop-blur-[2px]" />
        <Dialog.Content className="fixed inset-x-4 bottom-4 z-50 mx-auto max-h-[80dvh] max-w-md animate-fade-up overflow-y-auto rounded-3xl border border-line bg-raised p-6 shadow-float sm:top-[15%] sm:bottom-auto">
          <div className="flex items-start justify-between gap-4">
            <Dialog.Title className="text-lg font-semibold tracking-[-0.01em]">Pourquoi ce rappel ?</Dialog.Title>
            <Dialog.Close asChild>
              <Button variant="quiet" size="icon-sm" aria-label="Fermer">
                <X aria-hidden="true" />
              </Button>
            </Dialog.Close>
          </div>
          <Dialog.Description className="mt-1 text-sm text-ink-muted">{reminder.title}</Dialog.Description>
          {open && <WhyContent id={reminder.id} timeZone={timeZone} />}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
