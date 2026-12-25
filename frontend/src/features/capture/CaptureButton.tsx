import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { Lightbulb } from "lucide-react";
import { useEffect, useId, useState, type KeyboardEvent } from "react";

import { CaptureRefusedError, captureText } from "@/api/capture";
import { Button } from "@/components/ui/button";
import { DictationButton } from "@/features/speech/DictationButton";

/** Propriété CSS posée par le champ de la conversation : le bouton flotte au-dessus. */
export const COMPOSER_CLEARANCE_VAR = "--composer-clearance";

const NOTED_MS = 2500;

/**
 * Bouton « Noter une idée » (PR 62), toujours visible en bas à droite de chaque page : un
 * appui, la phrase, Entrée. Ou le micro (PR 63) : le texte entendu arrive dans le champ, on
 * le relit, puis Entrée. Le texte va au Core (/api/v1/capture), qui le range dans la boîte
 * à idées ; aucune carte de confirmation, c'est l'utilisateur lui-même qui écrit (D6).
 * Dans une conversation, il se pose au-dessus du champ de saisie (COMPOSER_CLEARANCE_VAR) ;
 * ailleurs, le bas des pages qui défilent (pb-24) laisse passer leur dernière ligne au-dessus.
 */
export function CaptureButton({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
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
    <div
        className="pointer-events-none fixed right-4 z-30 flex flex-col items-end gap-2 sm:right-6"
        style={{
          bottom: `calc(var(${COMPOSER_CLEARANCE_VAR}, 0px) + max(1rem, env(safe-area-inset-bottom)))`,
        }}
      >
        {noted && (
          <p
            role="status"
            className="pointer-events-auto animate-fade-up rounded-full bg-accent-soft px-4 py-1.5 text-sm text-ink shadow-float"
          >
            Idée notée
          </p>
        )}
        <Dialog.Root
          open={open}
          onOpenChange={(next) => {
            onOpenChange(next);
            if (next) setError(null);
          }}
        >
          <Dialog.Trigger asChild>
            <button
              type="button"
              aria-label="Noter une idée"
              title="Noter une idée"
              className="pointer-events-auto grid size-14 place-items-center rounded-full border border-line bg-raised text-accent shadow-float transition-[transform,background-color] duration-150 hover:bg-hover active:scale-95"
            >
              <Lightbulb aria-hidden="true" className="size-6" />
            </button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="scrim fixed inset-0 z-40 bg-[var(--scrim)] backdrop-blur-[2px]" />
            <Dialog.Content className="fixed inset-x-4 bottom-4 z-50 mx-auto max-w-md animate-fade-up rounded-3xl border border-line bg-raised p-6 shadow-float sm:top-1/3 sm:bottom-auto">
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
      </div>
  );
}
