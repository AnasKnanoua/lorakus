import { useEffect, useId, useRef, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { TextArea } from "@/components/ui/textarea";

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
  action = "Noter",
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
  /** Le mot du bouton. */
  action?: string;
  onSubmit: () => void;
  /** Entre le champ et le bouton. */
  children?: ReactNode;
}) {
  const errorId = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  // Un texte déjà écrit se reprend à la fin, pas au début.
  useEffect(() => {
    const end = field.current?.value.length ?? 0;
    field.current?.setSelectionRange(end, end);
  }, []);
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

  return (
    <form
      className="mt-1 flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <TextArea
        ref={field}
        autoFocus
        maxLength={max}
        aria-label={label}
        placeholder={hint}
        value={text}
        aria-invalid={error !== null}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => {
          onText(event.target.value);
        }}
        onEnter={submit}
        className="text-lg leading-7"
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
            {action}
          </Button>
        )}
      </div>
    </form>
  );
}
