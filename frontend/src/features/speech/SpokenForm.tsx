import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from "react";

import { Button } from "@/components/ui/button";

import { DictationButton } from "./DictationButton";
import { useDictation } from "./useDictation";

/**
 * Une phrase écrite ou dictée, puis « Noter » : la capture et l'avancement d'un projet. Comme dans
 * une conversation, le micro tant que rien n'est écrit, puis « Noter » à sa place, sous le pouce
 * droit. Une dictée s'ajoute à ce qui est écrit ; rien ne part sans un appui.
 */
export function SpokenForm({
  label,
  hint = label,
  max,
  text,
  onText,
  error,
  onError,
  busy,
  ready = text.trim() !== "",
  onSubmit,
  children,
}: {
  /** La question, lue par un lecteur d'écran ; affichée dans le champ vide sans `hint`. */
  label: string;
  hint?: string | undefined;
  max: number;
  text: string;
  onText: (words: string) => void;
  error: string | null;
  onError: (message: string | null) => void;
  busy: boolean;
  ready?: boolean;
  onSubmit: () => void;
  /** Entre le champ et le bouton. */
  children?: ReactNode;
}) {
  const errorId = useId();
  // La dictée répond après coup : ce qui a été écrit pendant qu'on parlait compte aussi.
  const latest = useRef({ text, onText });
  useEffect(() => {
    latest.current = { text, onText };
  });
  const dictation = useDictation({
    onText: (heard) => {
      const now = latest.current;
      now.onText(now.text.trim() === "" ? heard : `${now.text.trimEnd()} ${heard}`);
    },
    onError,
  });
  const talking = dictation.available && (text.trim() === "" || dictation.active);
  const submit = () => {
    if (!busy && ready) onSubmit();
  };

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Une phrase tient sur une ligne : Entrée note, même au clavier du téléphone.
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form
      className="mt-1 flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <textarea
        autoFocus
        maxLength={max}
        enterKeyHint="done"
        aria-label={label}
        placeholder={hint}
        value={text}
        aria-invalid={error !== null}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => {
          onText(event.target.value);
        }}
        onKeyDown={onKeyDown}
        className="field-sizing-content max-h-[40dvh] min-h-20 w-full resize-none rounded-field bg-soft px-4 py-3 text-lg leading-7 text-ink outline-none placeholder:text-ink-muted focus:shadow-[inset_0_0_0_2px_var(--accent)]"
      />
      {children}
      {error && (
        <p id={errorId} role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex min-h-14 items-center justify-end gap-2">
        <DictationButton dictation={dictation} main={talking} disabled={busy} className="size-14" />
        {!talking && (
          <Button type="submit" className="min-w-38" disabled={busy || !ready}>
            Noter
          </Button>
        )}
      </div>
    </form>
  );
}
