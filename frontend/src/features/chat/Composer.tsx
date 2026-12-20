import { ArrowUp } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { COMPOSER_CLEARANCE_VAR } from "@/features/capture/CaptureButton";
import { DictationButton } from "@/features/speech/DictationButton";
import { cn } from "@/lib/cn";

export const MAX_MESSAGE_CHARS = 8000;

/** Sur un ecran tactile, Entree va a la ligne ; on envoie avec le bouton. */
function enterSends(): boolean {
  return !window.matchMedia("(pointer: coarse)").matches;
}

/**
 * Zone de saisie flottante.
 *
 * - variant « hero » : au centre de l'accueil ; « docked » : en bas de la conversation, sur un
 *   fondu qui laisse deviner les messages qui defilent derriere (aucune ligne de separation).
 * - Les deux portent le nom de transition « composer » : en passant de l'accueil a la
 *   conversation, le navigateur fait glisser le champ du centre vers le bas.
 * - Micro (PR 63) : la dictee ajoute le texte entendu au champ, sans l'envoyer ; on le relit.
 * - leading / trailing : emplacements reserves aux futurs outils (piece jointe, choix du
 *   modele). Rien n'y est affiche tant que la fonction n'existe pas.
 */
export function Composer({
  onSend,
  disabled = false,
  busy = false,
  autoFocus = false,
  variant = "docked",
  leading,
  trailing,
  footer,
}: {
  onSend: (text: string) => void;
  disabled?: boolean;
  /** Une reponse s'ecrit : on peut preparer la suite, mais pas l'envoyer. */
  busy?: boolean;
  autoFocus?: boolean;
  variant?: "hero" | "docked";
  leading?: ReactNode;
  trailing?: ReactNode;
  footer?: ReactNode;
}) {
  const [text, setText] = useState("");
  const [dictationError, setDictationError] = useState<string | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const docked = useRef<HTMLDivElement>(null);
  const labelId = useId();
  const errorId = useId();
  const trimmed = text.trim();
  const tooLong = text.length > MAX_MESSAGE_CHARS;
  const canSend = !disabled && !busy && trimmed.length > 0 && !tooLong;

  // Hauteur ajustee au texte, jusqu'a environ huit lignes.
  useEffect(() => {
    const el = area.current;
    if (el) {
      el.style.height = "auto";
      el.style.height = `${String(Math.min(el.scrollHeight, 224))}px`;
    }
  }, [text]);

  // Champ en bas de la conversation : le bouton « Noter une idée » se pose juste au-dessus
  // (PR 62), quelle que soit la hauteur du champ (texte sur plusieurs lignes, erreur).
  useEffect(() => {
    const el = docked.current;
    if (!el) return;
    const root = document.documentElement;
    const update = () => {
      root.style.setProperty(COMPOSER_CLEARANCE_VAR, `${String(el.offsetHeight)}px`);
    };
    update();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(el);
    return () => {
      observer?.disconnect();
      root.style.removeProperty(COMPOSER_CLEARANCE_VAR);
    };
  }, [variant]);

  function send() {
    if (canSend) {
      onSend(trimmed);
      setText("");
      area.current?.focus();
    }
  }

  function dictated(heard: string) {
    setText((current) => (current.trim() === "" ? heard : `${current.trimEnd()} ${heard}`));
    area.current?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && enterSends()) {
      event.preventDefault();
      send();
    }
  }

  const field = (
    <div
      style={{ viewTransitionName: "composer" }}
      className={cn(
        "group/composer flex items-end gap-1 rounded-[26px] border border-line bg-raised p-2 pl-4 shadow-float",
        "transition-[border-color,box-shadow] duration-200",
        // Focus calme : la bordure s'eclaircit a peine, sans halo colore. Le champ est souvent
        // focalise d'office (ecran d'accueil) : un cadre vert permanent attirait l'oeil a tort.
        "focus-within:border-[color-mix(in_srgb,var(--ink)_22%,var(--line))]",
        tooLong && "border-danger",
      )}
    >
      {leading}
      <label id={labelId} className="sr-only">
        Message à Lorakus
      </label>
      <textarea
        ref={area}
        aria-labelledby={labelId}
        aria-invalid={tooLong}
        aria-describedby={tooLong ? errorId : undefined}
        rows={1}
        value={text}
        autoFocus={autoFocus}
        disabled={disabled}
        placeholder="Demande à Lorakus"
        onChange={(e) => {
          setText(e.target.value);
        }}
        onKeyDown={onKeyDown}
        className="max-h-56 min-h-10 flex-1 resize-none bg-transparent py-2 text-reading leading-6 text-ink outline-none placeholder:text-ink-faint disabled:opacity-60"
      />
      {trailing}
      <DictationButton onText={dictated} onError={setDictationError} disabled={disabled} />
      <button
        type="button"
        aria-label="Envoyer"
        onClick={send}
        disabled={!canSend}
        className={cn(
          "grid size-10 shrink-0 place-items-center rounded-full transition-[background-color,color,transform] duration-200",
          "active:scale-95 disabled:cursor-not-allowed",
          canSend ? "bg-accent text-accent-ink hover:brightness-110" : "bg-hover text-ink-faint",
        )}
      >
        <ArrowUp aria-hidden="true" className="size-5" strokeWidth={2.25} />
      </button>
    </div>
  );

  const error = (
    <>
      {tooLong && (
        <p id={errorId} role="alert" className="mt-2 px-4 text-sm text-danger">
          Message trop long : {text.length} caractères sur {MAX_MESSAGE_CHARS} au maximum.
        </p>
      )}
      {dictationError !== null && (
        <p role="alert" className="mt-2 px-4 text-sm text-danger">
          {dictationError}
        </p>
      )}
    </>
  );

  if (variant === "hero") {
    return (
      <div className="w-full">
        {field}
        {error}
        {footer}
      </div>
    );
  }

  return (
    <div ref={docked} className="pointer-events-none absolute inset-x-0 bottom-0 z-10">
      {/* Fondu : les messages s'effacent sous le champ au lieu d'etre coupes par une ligne. */}
      <div className="h-8 bg-gradient-to-t from-background to-transparent" />
      <div className="pointer-events-auto bg-background px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-6">
        <div className="mx-auto max-w-3xl">
          {field}
          {error}
          {footer}
        </div>
      </div>
    </div>
  );
}
