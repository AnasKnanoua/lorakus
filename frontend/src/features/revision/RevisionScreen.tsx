import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink } from "lucide-react";
import { useState } from "react";

import { ModuleDisabledError } from "@/api/client";
import { RevisionRefusedError, saveRevision, sessionDone, type RevisionDraft, type RevisionSettings } from "@/api/revision";
import { EnableModule } from "@/components/EnableModule";
import { Button, buttonVariants } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { Card, Group, List, RowSwitch, RowValue } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { accountSettingsQuery, revisionQuery } from "@/lib/queries";

/** Jours ISO : 1 (lundi) à 7 (dimanche), comme le serveur. */
const DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"] as const;

/** « lundi à vendredi », « tous les jours », « lundi, jeudi ». */
export function daysText(days: number[]): string {
  if (days.length === DAYS.length) return "tous les jours";
  const names = days.map((day) => DAYS[day - 1] ?? "");
  const first = days[0] ?? 0;
  const inARow = days.every((day, index) => day === first + index);
  return names.length > 2 && inARow ? `${names[0] ?? ""} à ${names.at(-1) ?? ""}` : names.join(", ");
}

/** « jeudi 26 novembre à 18:00 », dans le fuseau du compte. */
function moment(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("fr-FR", {
    weekday: "long",
    day: "numeric",
    month: "long",
    hour: "2-digit",
    minute: "2-digit",
    timeZone,
  }).format(new Date(iso));
}

/**
 * Page « Révisions » (D-AC) : ouvrir une page extérieure, noter la session du jour, et les réglages
 * du rappel, un par ligne. Autonome : aucun composant propre ailleurs.
 */
export function RevisionScreen() {
  const revision = useQuery(revisionQuery);
  const account = useQuery(accountSettingsQuery);
  return (
    <>
      <TopBar back={false} />
      <Page title="Révisions">
        {revision.error instanceof ModuleDisabledError ? (
          <EnableModule
            id="revision"
            title="Active les révisions"
            help="Tu choisiras ensuite l'heure, les jours et le lien de ta page."
          />
        ) : revision.isPending || account.isPending ? (
          <p className="text-ink-muted" aria-busy="true">
            Chargement…
          </p>
        ) : revision.isError || account.isError ? (
          <p role="alert" className="text-danger">
            Impossible de charger tes révisions. Réessaie dans un instant.
          </p>
        ) : (
          <Loaded settings={revision.data} timeZone={account.data.timezone} />
        )}
      </Page>
    </>
  );
}

type Field = "url" | "time" | "days";

function useSave(onSaved?: () => void) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: saveRevision,
    onSuccess: async (saved) => {
      queryClient.setQueryData(revisionQuery.queryKey, saved);
      onSaved?.();
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    },
  });
}

function Refusal({ error }: { error: unknown }) {
  return error ? (
    <p role="alert" className="mt-3 text-sm text-danger">
      {error instanceof RevisionRefusedError ? error.message : "L'enregistrement a échoué. Réessaie."}
    </p>
  ) : null;
}

function Loaded({ settings, timeZone }: { settings: RevisionSettings; timeZone: string }) {
  const [field, setField] = useState<Field | null>(null);
  const save = useSave();
  const { enabled, remind_at, days, url } = settings;
  const draft: RevisionDraft = { enabled, remind_at, days, url };
  const open = (next: Field) => () => {
    setField(next);
  };
  const close = () => {
    setField(null);
  };
  return (
    <>
      {url ? (
        <Session url={url} done={settings.done_today} />
      ) : (
        <Card className="flex flex-col gap-4">
          <p>Donne le lien de ta page de révision : Lorakus l'ouvrira d'ici.</p>
          <Button onClick={open("url")}>Ajouter le lien</Button>
        </Card>
      )}
      <Group
        title="Rappel"
        help={settings.next_at ? `Prochain rappel : ${moment(settings.next_at, timeZone)}.` : "Aucun rappel prévu."}
      >
        <List>
          <RowSwitch
            title="Me rappeler ma session"
            checked={enabled}
            disabled={save.isPending}
            onChange={(next) => {
              save.mutate({ ...draft, enabled: next });
            }}
          />
          <RowValue title="Heure" value={remind_at} onClick={open("time")} />
          <RowValue title="Jours" value={daysText(days)} onClick={open("days")} />
          {url && <RowValue title="Lien de ta page" onClick={open("url")} />}
        </List>
        <Refusal error={save.error} />
      </Group>
      <SheetFor value={field} onClose={close}>
        {(shown) => <Edit field={shown} draft={draft} onDone={close} />}
      </SheetFor>
    </>
  );
}

function Session({ url, done }: { url: string; done: boolean }) {
  const queryClient = useQueryClient();
  const finish = useMutation({
    mutationFn: sessionDone,
    onSuccess: async (saved) => {
      queryClient.setQueryData(revisionQuery.queryKey, saved);
      // La carte du jour a disparu de Ma journée.
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    },
  });
  return (
    <section aria-label="Session du jour" className="flex flex-col gap-2.5">
      {/* Le serveur n'accepte que https ; revérifié ici, car ce lien devient un vrai lien. */}
      {url.startsWith("https://") && (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          referrerPolicy="no-referrer"
          className={cn(buttonVariants({ variant: "primary" }), "w-full")}
        >
          <ExternalLink aria-hidden="true" />
          Ouvrir mes révisions
        </a>
      )}
      {done ? (
        <p role="status" className="flex min-h-14 items-center justify-center gap-2 font-semibold">
          <Check aria-hidden="true" className="size-6 text-kind-revision" />
          Session faite aujourd'hui
        </p>
      ) : (
        <Button
          variant="secondary"
          disabled={finish.isPending}
          onClick={() => {
            finish.mutate();
          }}
        >
          Session faite
        </Button>
      )}
      {finish.isError && (
        <p role="alert" className="text-sm text-danger">
          La session n'a pas pu être notée. Réessaie.
        </p>
      )}
    </section>
  );
}

const FIELDS: Record<Field, { title: string; label: string }> = {
  url: { title: "Lien de ta page de révision", label: "Adresse de la page" },
  time: { title: "Heure du rappel", label: "Heure" },
  days: { title: "Jours du rappel", label: "Jours" },
};

/** Un réglage à la fois ; les autres sont renvoyés tels quels. */
function Edit({ field, draft, onDone }: { field: Field; draft: RevisionDraft; onDone: () => void }) {
  const [next, setNext] = useState(draft);
  const save = useSave(onDone);
  const { title, label } = FIELDS[field];
  return (
    <Sheet title={title}>
      <form
        className="mt-5"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate({ ...next, url: next.url?.trim() || null });
        }}
      >
        {field === "url" && (
          <Input
            type="url"
            inputMode="url"
            aria-label={label}
            autoFocus
            autoComplete="off"
            spellCheck={false}
            placeholder="https://"
            value={next.url ?? ""}
            onChange={(event) => {
              setNext({ ...next, url: event.target.value });
            }}
          />
        )}
        {field === "time" && (
          <Input
            type="time"
            aria-label={label}
            autoFocus
            value={next.remind_at}
            onChange={(event) => {
              setNext({ ...next, remind_at: event.target.value });
            }}
          />
        )}
        {field === "days" && (
          <div role="group" aria-label={label} className="grid grid-cols-2 gap-2">
            {DAYS.map((name, index) => {
              const day = index + 1;
              const chosen = next.days.includes(day);
              return (
                <Chip
                  key={name}
                  pressed={chosen}
                  onPress={() => {
                    setNext({ ...next, days: chosen ? next.days.filter((d) => d !== day) : [...next.days, day].sort() });
                  }}
                >
                  <span className="first-letter:uppercase">{name}</span>
                </Chip>
              );
            })}
          </div>
        )}
        <Refusal error={save.error} />
        <Button
          type="submit"
          className="mt-5 w-full"
          disabled={save.isPending || !next.remind_at || next.days.length === 0}
        >
          Enregistrer
        </Button>
      </form>
    </Sheet>
  );
}
