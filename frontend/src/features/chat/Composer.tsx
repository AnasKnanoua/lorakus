import { ArrowUp } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { DictationButton } from "@/features/speech/DictationButton";
import { useDictation } from "@/features/speech/useDictation";
import { cn } from "@/lib/cn";
import { touchScreen } from "@/lib/touch";

export const MAX_MESSAGE_CHARS = 8000;

/**
 * Le champ, en bas de la conversation, sur un fondu qui laisse deviner les messages derriere (aucune
 * ligne de separation). Il porte le nom de transition « composer » : il reste a sa place quand une
 * nouvelle conversation devient une conversation.
 *
 * Un seul bouton a droite, comme dans une messagerie : le micro quand le champ est vide, l'envoi des
 * qu'il y a du texte. Le micro reste alors a cote, discret, pour ajouter une dictee. La dictee (PR 63)
 * n'envoie rien : on relit d'abord.
 */
export function Composer({
  onSend,
  disabled = false,
  busy = false,
  autoFocus = false,
  aboveBar = false,
  footer,
}: {
  onSend: (text: string) => void;
  disabled?: boolean;
  /** Une reponse s'ecrit : on peut preparer la suite, mais pas l'envoyer. */
  busy?: boolean;
  autoFocus?: boolean;
  /** La barre du bas est dessous, et garde deja la place du bord de l'ecran. */
  aboveBar?: boolean;
  footer?: ReactNode;
}) {
  const [text, setText] = useState("");
  const [dictationError, setDictationError] = useState<string | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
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

  const dictation = useDictation({ onText: dictated, onError: setDictationError });
  // Pendant une dictee, rien ne vient sous le doigt qui va toucher « Arreter ».
  const talking = dictation.available && (trimmed === "" || dictation.active);

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Au doigt, Entree va a la ligne : on envoie avec le bouton.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !touchScreen()) {
      event.preventDefault();
      send();
    }
  }

  const field = (
    <div
      style={{ viewTransitionName: "composer" }}
      className={cn(
        "flex items-end gap-0.5 rounded-[30px] bg-raised p-1 pl-5 shadow-float",
        tooLong && "shadow-[inset_0_0_0_2px_var(--danger)]",
      )}
    >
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
        placeholder="Écris à Lorakus"
        onChange={(e) => {
          setText(e.target.value);
        }}
        onKeyDown={onKeyDown}
        className="max-h-56 min-h-12 flex-1 resize-none bg-transparent py-3 text-reading leading-6 text-ink outline-none placeholder:text-ink-muted disabled:opacity-60"
      />
      <DictationButton dictation={dictation} main={talking} disabled={disabled} />
      {!talking && (
        <button
          type="button"
          aria-label="Envoyer"
          onClick={send}
          disabled={!canSend}
          className={cn(
            "grid size-12 shrink-0 place-items-center rounded-full transition-[background-color,color,scale]",
            "active:scale-95 disabled:cursor-not-allowed",
            canSend ? "bg-accent text-accent-ink hover:brightness-110" : "bg-soft text-ink-muted",
          )}
        >
          <ArrowUp aria-hidden="true" className="size-6" />
        </button>
      )}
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

  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10">
      {/* Fondu : les messages s'effacent sous le champ au lieu d'etre coupes par une ligne. */}
      <div className="h-8 bg-gradient-to-t from-background to-transparent" />
      <div
        className={cn(
          "pointer-events-auto bg-background px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-6",
          aboveBar && "max-lg:pb-3",
        )}
      >
        <div className="mx-auto max-w-3xl">
          {field}
          {error}
          {footer}
        </div>
      </div>
    </div>
  );
}
