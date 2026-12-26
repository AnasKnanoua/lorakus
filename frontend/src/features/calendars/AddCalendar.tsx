import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { SubscriptionRefusedError, addSubscription } from "@/api/calendars";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

function refusal(error: unknown): string {
  if (error instanceof SubscriptionRefusedError) return error.message;
  // Seul un module désactivé rend 404 ici.
  if (error instanceof ApiError && error.status === 404) return "Active d'abord les calendriers.";
  return "L'ajout a échoué. Réessaie.";
}

/** Ajouter un calendrier (bouton de la page Calendriers). L'adresse secrète ne reste nulle part. */
export function AddCalendar({ onDone }: { onDone: (said: string) => void }) {
  const queryClient = useQueryClient();
  const id = useId();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const add = useMutation({
    mutationFn: () => addSubscription(name, url),
    onSuccess: async () => {
      onDone("Calendrier ajouté");
      await queryClient.invalidateQueries({ queryKey: ["calendars"] });
    },
  });
  return (
    <form
      aria-label="Ajouter un calendrier"
      className="mt-5 flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        add.mutate();
      }}
    >
      <label htmlFor={`${id}-name`} className="text-sm text-ink-muted">
        Nom
      </label>
      <Input
        id={`${id}-name`}
        value={name}
        maxLength={80}
        required
        autoFocus
        autoComplete="off"
        placeholder="Emploi du temps"
        enterKeyHint="next"
        onChange={(event) => {
          setName(event.target.value);
        }}
      />
      <label htmlFor={`${id}-url`} className="mt-2 text-sm text-ink-muted">
        Adresse secrète au format iCal
      </label>
      <Input
        id={`${id}-url`}
        type="url"
        inputMode="url"
        value={url}
        required
        autoComplete="off"
        spellCheck={false}
        placeholder="https://"
        aria-describedby={`${id}-help`}
        onChange={(event) => {
          setUrl(event.target.value);
        }}
      />
      <p id={`${id}-help`} className="text-sm text-ink-muted">
        Dans Google Agenda : Paramètres, ton agenda, «&nbsp;Adresse secrète au format iCal&nbsp;». Elle est chiffrée et ne
        s'affichera plus jamais en entier.
      </p>
      {add.isError && (
        <p role="alert" className="text-sm text-danger">
          {refusal(add.error)}
        </p>
      )}
      <Button type="submit" className="mt-3" disabled={add.isPending}>
        Ajouter
      </Button>
    </form>
  );
}
