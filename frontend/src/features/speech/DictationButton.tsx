import { LoaderCircle, Mic, Square } from "lucide-react";

import { cn } from "@/lib/cn";

import type { Dictation } from "./useDictation";

function clock(seconds: number): string {
  return `${String(Math.floor(seconds / 60))}:${String(seconds % 60).padStart(2, "0")}`;
}

/**
 * Le micro, tout à droite, sous le pouce. `main` : le champ est vide, c'est le seul bouton ; sinon il
 * s'efface à côté de l'envoi, pour ajouter une dictée au texte.
 */
export function DictationButton({
  dictation,
  main,
  disabled = false,
  className,
}: {
  dictation: Dictation;
  main: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const { phase } = dictation;
  if (!dictation.available) return null;

  const recording = phase.kind === "recording";
  const busy = phase.kind === "transcribing";
  const label = recording
    ? `Arrêter la dictée (${clock(phase.seconds)})`
    : busy
      ? "Transcription en cours"
      : "Dicter";

  return (
    <div className="flex shrink-0 items-center gap-1.5">
      {recording && (
        <span aria-hidden="true" className="text-sm tabular-nums text-danger">
          {clock(phase.seconds)}
        </span>
      )}
      <button
        type="button"
        aria-label={label}
        title={label}
        aria-pressed={recording}
        disabled={(disabled && !recording) || busy}
        onClick={dictation.toggle}
        className={cn(
          "grid size-12 shrink-0 place-items-center rounded-full transition-[background-color,color,scale]",
          "active:scale-95 disabled:cursor-not-allowed disabled:opacity-60",
          recording
            ? "bg-danger text-background hover:brightness-110"
            : main
              ? "bg-accent text-accent-ink hover:brightness-110"
              : "text-ink-muted hover:bg-hover hover:text-ink",
          className,
        )}
      >
        {recording ? (
          <Square aria-hidden="true" className="size-4" fill="currentColor" />
        ) : busy ? (
          <LoaderCircle aria-hidden="true" className="size-6 animate-spin" />
        ) : (
          <Mic aria-hidden="true" className="size-6" />
        )}
      </button>
      <span aria-live="polite" className="sr-only">
        {recording ? "Enregistrement en cours" : busy ? "Transcription en cours" : ""}
      </span>
    </div>
  );
}
