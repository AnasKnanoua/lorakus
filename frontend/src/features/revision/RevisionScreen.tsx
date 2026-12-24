import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink } from "lucide-react";
import { useId, useState, type SyntheticEvent } from "react";

import { ModuleDisabledError } from "@/api/client";
import { enableModule } from "@/api/modules";
import { RevisionRefusedError, saveRevision, sessionDone, type RevisionSettings } from "@/api/revision";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { accountSettingsQuery, revisionQuery } from "@/lib/queries";

/** Jours ISO : 1 (lundi) à 7 (dimanche), comme le serveur. */
const DAYS = [
  [1, "Lun", "Lundi"],
  [2, "Mar", "Mardi"],
  [3, "Mer", "Mercredi"],
  [4, "Jeu", "Jeudi"],
  [5, "Ven", "Vendredi"],
  [6, "Sam", "Samedi"],
  [7, "Dim", "Dimanche"],
] as const;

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
 * Page « Révisions » : ouvre une page extérieure, note la session du jour, règle le rappel.
 * Autonome (aucun composant propre ailleurs) : atteinte par le rappel et par le pied de la
 * barre latérale, sans entrée dans la navigation.
 */
export function RevisionScreen() {
  const revision = useQuery(revisionQuery);
  const account = useQuery(accountSettingsQuery);
  return (
    <>
      <TopBar />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="page-enter mx-auto flex max-w-2xl flex-col gap-7 px-5 pb-24 sm:px-6">
          <header className="pt-2">
            <h1 className="text-2xl font-semibold">Révisions</h1>
            <p className="mt-1 text-sm text-ink-faint">Cinq minutes par jour, sur ta page de révision.</p>
          </header>
          {revision.error instanceof ModuleDisabledError ? (
            <EnableRevision />
          ) : revision.isPending || account.isPending ? (
            <p className="text-sm text-ink-faint" aria-busy="true">
              Chargement…
            </p>
          ) : revision.isError || account.isError ? (
            <p role="alert" className="text-danger">
              Impossible de charger tes révisions. Réessaie dans un instant.
            </p>
          ) : (
            <>
              {revision.data.url && <Session url={revision.data.url} done={revision.data.done_today} />}
              <Settings settings={revision.data} timeZone={account.data.timezone} />
            </>
          )}
        </div>
      </div>
    </>
  );
}

function EnableRevision() {
  const queryClient = useQueryClient();
  const enable = useMutation({
    mutationFn: () => enableModule("revision"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["revision"] }),
  });
  return (
    <section aria-labelledby="enable-title" className="rounded-2xl bg-raised p-5">
      <h2 id="enable-title" className="text-base font-medium">
        Active les révisions
      </h2>
      <p className="mt-1 text-sm text-ink-muted">
        Une seule fois. Tu choisiras ensuite l'heure, les jours et le lien de ta page.
      </p>
      <Button
        className="mt-4"
        size="sm"
        disabled={enable.isPending}
        onClick={() => {
          enable.mutate();
        }}
      >
        Activer
      </Button>
      {enable.isError && (
        <p role="alert" className="mt-2 text-sm text-danger">
          L'activation a échoué. Réessaie dans un instant.
        </p>
      )}
    </section>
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
    <section aria-label="Session du jour" className="flex flex-col gap-3">
      {/* Le serveur n'accepte que https ; revérifié ici, car ce lien devient un vrai lien. */}
      {url.startsWith("https://") && (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          referrerPolicy="no-referrer"
          className={cn(buttonVariants({ variant: "primary" }), "h-14 w-full rounded-2xl text-md")}
        >
          <ExternalLink aria-hidden="true" />
          Ouvrir mes révisions
        </a>
      )}
      {done ? (
        <p role="status" className="flex items-center justify-center gap-2 py-2 text-base text-ink-muted">
          <Check aria-hidden="true" className="size-[18px] text-accent" />
          Session faite aujourd'hui : plus de rappel avant la prochaine.
        </p>
      ) : (
        <Button
          variant="secondary"
          disabled={finish.isPending}
          onClick={() => {
            finish.mutate();
          }}
        >
          <Check aria-hidden="true" />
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

function Settings({ settings, timeZone }: { settings: RevisionSettings; timeZone: string }) {
  const queryClient = useQueryClient();
  const id = useId();
  const [enabled, setEnabled] = useState(settings.enabled);
  const [time, setTime] = useState(settings.remind_at);
  const [days, setDays] = useState<number[]>(settings.days);
  const [url, setUrl] = useState(settings.url ?? "");
  const save = useMutation({
    mutationFn: saveRevision,
    onSuccess: async (saved) => {
      queryClient.setQueryData(revisionQuery.queryKey, saved);
      setUrl(saved.url ?? "");
      await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    },
  });

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    save.mutate({ enabled, remind_at: time, days, url: url.trim() || null });
  }

  return (
    <section aria-labelledby={`${id}-title`} className="flex flex-col gap-2">
      <h2 id={`${id}-title`} className="px-3 text-sm font-medium text-ink-faint">
        Rappel
      </h2>
      <form onSubmit={submit} className="flex flex-col gap-5 rounded-2xl bg-raised px-4 py-4" noValidate>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-url`} className="text-sm text-ink-muted">
            Lien de ta page de révision
          </label>
          <Input
            id={`${id}-url`}
            type="url"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            placeholder="https://"
            value={url}
            onChange={(event) => {
              setUrl(event.target.value);
            }}
          />
        </div>
        <div className="flex items-start gap-3">
          <input
            id={`${id}-enabled`}
            type="checkbox"
            className="mt-1 size-4 accent-[var(--accent)]"
            checked={enabled}
            onChange={(event) => {
              setEnabled(event.target.checked);
            }}
          />
          <label htmlFor={`${id}-enabled`} className="text-base text-ink">
            Me rappeler ma session
          </label>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-time`} className="text-sm text-ink-muted">
            Heure
          </label>
          <Input
            id={`${id}-time`}
            type="time"
            required
            className="w-36"
            value={time}
            onChange={(event) => {
              setTime(event.target.value);
            }}
          />
        </div>
        <fieldset>
          <legend className="text-sm text-ink-muted">Jours</legend>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {DAYS.map(([day, short, full]) => (
              <button
                key={day}
                type="button"
                aria-label={full}
                aria-pressed={days.includes(day)}
                onClick={() => {
                  setDays(days.includes(day) ? days.filter((d) => d !== day) : [...days, day].sort());
                }}
                className={cn(
                  buttonVariants({ variant: "outline", size: "sm" }),
                  "h-10",
                  days.includes(day) && "border-transparent bg-accent-soft text-accent hover:bg-accent-soft",
                )}
              >
                {short}
              </button>
            ))}
          </div>
        </fieldset>
        <div className="flex flex-col items-start gap-2">
          <Button type="submit" variant="secondary" className="bg-hover" disabled={save.isPending || !time || days.length === 0}>
            Enregistrer
          </Button>
          {days.length === 0 && <p className="text-sm text-ink-muted">Choisis au moins un jour.</p>}
          {save.isSuccess && (
            <p role="status" className="text-sm text-ink-muted">
              Enregistré.
            </p>
          )}
          {save.isError && (
            <p role="alert" className="text-sm text-danger">
              {save.error instanceof RevisionRefusedError ? save.error.message : "L'enregistrement a échoué. Réessaie."}
            </p>
          )}
        </div>
      </form>
      <p className="px-3 text-sm text-ink-faint">
        {settings.next_at
          ? `Prochain rappel : ${moment(settings.next_at, timeZone)}.`
          : "Aucun rappel prévu."}{" "}
        Il apparaît dans Ma journée et en notification, après un cours ou un rendez-vous s'il y en a un.
      </p>
    </section>
  );
}
