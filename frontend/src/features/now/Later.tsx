import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError } from "@/api/client";
import { postponeReminder, type Comeback } from "@/api/notifications";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/cn";

import { comebackParts } from "./comeback";
import { Failure, MAIN, SIDE } from "./parts";

/**
 * La réponse à « Plus tard » : l'heure en grand, la raison dessous, une autre heure en un geste.
 * La même à l'arrivée d'une notification et, en plus court (`compact`), à la place du rappel dans
 * Ma journée.
 */
export function Later({
  id,
  comeback,
  onChange,
  timeZone,
  compact = false,
}: {
  id: string;
  comeback: Comeback;
  onChange: (next: Comeback) => void;
  timeZone: string | undefined;
  compact?: boolean;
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
  const { what, when, reason } = comebackParts(comeback, timeZone);
  return (
    <>
      <p role="status" className={cn("text-ink-muted", compact ? "min-w-0 flex-1 text-sm" : "text-md")}>
        {what}
        {when && (
          <>
            {" "}
            <span className={cn("block font-semibold text-ink", compact ? "text-xl" : "text-2xl")}>{when}</span>
          </>
        )}
        {reason && <> {reason}</>}
      </p>
      {comeback.returns_at !== null &&
        (hour === null ? (
          <Button
            variant="secondary"
            size={compact ? "sm" : "md"}
            className={compact ? undefined : MAIN}
            onClick={() => {
              setHour("");
            }}
          >
            Autre heure
          </Button>
        ) : (
          <form
            className={cn("flex gap-2", compact && "w-full")}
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
    </>
  );
}
