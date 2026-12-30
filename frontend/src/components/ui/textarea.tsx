import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

/**
 * Un texte qui grandit avec ce qu'on écrit, jusqu'à 40 % de la hauteur de l'écran. Il tient sur une
 * ligne : Entrée l'envoie (`onEnter`), même au clavier du téléphone.
 */
export function TextArea({ onEnter, className, ...props }: ComponentProps<"textarea"> & { onEnter: () => void }) {
  return (
    <textarea
      enterKeyHint="done"
      onKeyDown={(event) => {
        if (event.key === "Enter" && !event.nativeEvent.isComposing) {
          event.preventDefault();
          onEnter();
        }
      }}
      className={cn(
        "field-sizing-content max-h-[40dvh] min-h-20 w-full resize-none rounded-field bg-soft px-4 py-3 text-ink outline-none placeholder:text-ink-muted focus:shadow-[inset_0_0_0_2px_var(--accent)]",
        className,
      )}
      {...props}
    />
  );
}
