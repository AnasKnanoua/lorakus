import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

/**
 * Champ de saisie : 54 px, texte de 17 px (pas de zoom automatique des navigateurs mobiles). La touche
 * Entrée du clavier dit ce qu'elle fait : « OK » par défaut ; `next` s'il reste un champ à écrire.
 */
export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      enterKeyHint="done"
      className={cn(
        "h-13.5 w-full rounded-field bg-soft px-4 text-base text-ink placeholder:text-ink-muted focus-visible:shadow-[inset_0_0_0_2px_var(--accent)] focus-visible:outline-none",
        className,
      )}
      {...props}
    />
  );
}
