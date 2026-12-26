import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "@/lib/cn";

/**
 * Boutons de Lorakus (docs/frontend.md, « Système de design ») : des pilules.
 * Une seule action principale (primary) par zone ; le reste est secondary ou quiet.
 * Hauteurs : md 56 px, sm 48 px, icônes 48 px. Rien au-dessous de 48 px : c'est la cible d'un
 * doigt. `outline` a la même forme que `secondary` (à retirer à la fin de la refonte).
 */
export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-semibold whitespace-nowrap transition-[background-color,color,opacity,transform] duration-150 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-40 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-accent text-accent-ink hover:brightness-110",
        secondary: "bg-soft text-ink hover:brightness-95 dark:hover:brightness-125",
        quiet: "text-ink-muted hover:bg-soft hover:text-ink",
        outline: "bg-soft text-ink hover:brightness-95 dark:hover:brightness-125",
        danger: "bg-danger text-background hover:brightness-110",
        "danger-quiet": "text-danger hover:bg-danger-soft",
      },
      size: {
        md: "h-14 px-6 text-base [&_svg]:size-6",
        sm: "h-12 px-4 text-sm [&_svg]:size-5",
        icon: "size-12 [&_svg]:size-6",
        "icon-sm": "size-12 [&_svg]:size-5",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export function Button({ className, variant, size, type = "button", ...props }: ButtonProps) {
  return <button type={type} className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
