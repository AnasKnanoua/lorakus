import type { InputHTMLAttributes } from "react";

import { cn } from "@/lib/cn";

/** Champ de saisie : 54 px, texte de 17 px (pas de zoom automatique des navigateurs mobiles). */
export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "h-13.5 w-full rounded-field bg-soft px-4 text-base text-ink placeholder:text-ink-muted focus-visible:shadow-[inset_0_0_0_2px_var(--accent)] focus-visible:outline-none",
        className,
      )}
      {...props}
    />
  );
}
