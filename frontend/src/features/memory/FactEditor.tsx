import { useId, useState } from "react";

import { ApiError, errorCode } from "@/api/client";
import { CATEGORIES, CATEGORY_LABELS, type Category } from "@/api/memory";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { touchScreen } from "@/lib/touch";

export const MAX_FACT_CHARS = 300;

/** Saisie d'un souvenir : une phrase et sa catégorie. À poser dans une feuille. */
export function FactEditor({
  initialContent = "",
  initialCategory = "preference",
  submitLabel,
  onSubmit,
}: {
  initialContent?: string;
  initialCategory?: Category;
  submitLabel: string;
  onSubmit: (content: string, category: Category) => Promise<void>;
}) {
  const [content, setContent] = useState(initialContent);
  const [category, setCategory] = useState<Category>(initialCategory);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();
  const text = content.trim();

  function submit() {
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    onSubmit(text, category)
      .catch((cause: unknown) => {
        setError(messageFor(cause));
      })
      .finally(() => {
        setBusy(false);
      });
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
        // Un souvenir qui existe : on vient souvent le lire ou le supprimer, le clavier cacherait la suite.
        autoFocus={initialContent === "" || !touchScreen()}
        rows={3}
        maxLength={MAX_FACT_CHARS}
        enterKeyHint="done"
        aria-label="Texte du souvenir"
        placeholder="Je préfère réviser le soir"
        value={content}
        aria-invalid={error !== null}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => {
          setContent(event.target.value);
        }}
        onKeyDown={(event) => {
          // Un souvenir tient sur une ligne : Entrée enregistre, comme « Noter ».
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit();
          }
        }}
        className="w-full resize-none rounded-field bg-soft px-4 py-3 text-lg leading-7 text-ink outline-none placeholder:text-ink-muted focus:shadow-[inset_0_0_0_2px_var(--accent)]"
      />
      <div role="group" aria-label="Catégorie" className="flex flex-wrap gap-2">
        {CATEGORIES.map((c) => (
          <Chip
            key={c}
            pressed={c === category}
            onPress={() => {
              setCategory(c);
            }}
          >
            {CATEGORY_LABELS[c]}
          </Chip>
        ))}
      </div>
      {error && (
        <p id={errorId} role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <Button type="submit" className="w-full" disabled={busy || !text}>
        {submitLabel}
      </Button>
    </form>
  );
}

export function messageFor(cause: unknown): string {
  if (!(cause instanceof ApiError)) {
    return "L'opération a échoué. Réessaie.";
  }
  const code = errorCode(cause.detail);
  if (code === "duplicate") {
    return "Ce souvenir existe déjà.";
  }
  if (code === "limit") {
    return "Tu as atteint le nombre maximal de souvenirs : supprimes-en d'abord.";
  }
  if (cause.status === 422) {
    return "Texte refusé : une seule ligne, 300 caractères au plus.";
  }
  return "L'opération a échoué. Réessaie.";
}
