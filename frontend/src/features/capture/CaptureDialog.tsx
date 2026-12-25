import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, type KeyboardEvent } from "react";

import { CaptureRefusedError, captureText } from "@/api/capture";
import { Button } from "@/components/ui/button";
import { DictationButton } from "@/features/speech/DictationButton";

const NOTED_MS = 2500;

/**
 * « Noter » (PR 62, puis la barre des trois endroits) : un appui, la phrase, Entrée. Ou le
 * micro (PR 63) : le texte entendu arrive dans le champ, on le relit, puis Entrée. Le texte va
 * au Core (/api/v1/capture), qui le range dans la boîte à idées ; aucune carte de
 * confirmation, c'est l'utilisateur lui-même qui écrit (D6).
 */
export function CaptureDialog({
  open,
  onOpenChange,
  returnFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Rend le focus au bouton qui a ouvert la fenêtre : il y en a plusieurs dans l'application. */
  returnFocus: () => void;
}) {
  const queryClient = useQueryClient();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [noted, setNoted] = useState(false);
  const fieldId = useId();
  const errorId = useId();

  useEffect(() => {
    if (!noted) return;
    const timer = setTimeout(() => {
      setNoted(false);
    }, NOTED_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [noted]);

  async function submit() {
    if (busy || text.trim() === "") return;
    setBusy(true);
    setError(null);
    try {
      await captureText(text);
      setText("");
      onOpenChange(false);
      setNoted(true);
      await queryClient.invalidateQueries({ queryKey: ["projects", "ideas"] });
    } catch (failure) {
      // Le texte reste dans le champ : rien n'est perdu.
      setError(
        failure instanceof CaptureRefusedError ? failure.message : "Je n'ai pas pu noter ton idée. Réessaie.",
      );
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Une idée tient sur une ligne : Entrée note, même au clavier du téléphone.
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <>
      {noted && (
        <p
          role="status"
          className="absolute top-3 left-1/2 z-30 -translate-x-1/2 animate-fade-in rounded-full bg-accent-soft px-4 py-1.5 text-sm text-ink shadow-float"
        >
          Idée notée
        </p>
      )}
      <Dialog.Root
        open={open}
        onOpenChange={(next) => {
          onOpenChange(next);
          setError(null);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="scrim fixed inset-0 z-40 bg-[var(--scrim)] backdrop-blur-[2px]" />
          <Dialog.Content
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              returnFocus();
            }}
            className="fixed inset-x-4 bottom-4 z-50 mx-auto max-w-md animate-fade-up rounded-3xl border border-line bg-raised p-6 shadow-float sm:top-1/3 sm:bottom-auto"
          >
            <Dialog.Title className="text-lg font-semibold tracking-[-0.01em]">Noter une idée</Dialog.Title>
            <Dialog.Description className="mt-1 text-sm text-ink-muted">
              Elle va dans ta boîte à idées. Entrée pour noter.
            </Dialog.Description>
            <form
              className="mt-4 flex flex-col gap-3"
              onSubmit={(event) => {
                event.preventDefault();
                void submit();
              }}
            >
              <label htmlFor={fieldId} className="sr-only">
                Ton idée
              </label>
              <textarea
                id={fieldId}
                autoFocus
                rows={3}
                maxLength={4096}
                enterKeyHint="done"
                value={text}
                aria-invalid={error !== null}
                aria-describedby={error ? errorId : undefined}
                placeholder="Une appli pour réviser les partiels…"
                onChange={(event) => {
                  setText(event.target.value);
                }}
                onKeyDown={onKeyDown}
                className="w-full resize-none rounded-xl border border-line bg-background px-3 py-2 text-reading leading-6 text-ink outline-none placeholder:text-ink-faint focus:border-[color-mix(in_srgb,var(--ink)_22%,var(--line))]"
              />
              {error && (
                <p id={errorId} role="alert" className="text-sm text-danger">
                  {error}
                </p>
              )}
              <div className="flex items-center justify-end gap-2">
                <DictationButton
                  className="mr-auto"
                  disabled={busy}
                  onText={(heard) => {
                    setText((current) => (current.trim() === "" ? heard : `${current.trimEnd()} ${heard}`));
                  }}
                  onError={setError}
                />
                <Dialog.Close asChild>
                  <Button variant="outline">Annuler</Button>
                </Dialog.Close>
                <Button type="submit" disabled={busy || text.trim() === ""}>
                  Noter
                </Button>
              </div>
            </form>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
