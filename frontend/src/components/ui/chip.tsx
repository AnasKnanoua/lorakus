import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

/** Un choix parmi quelques-uns, visible sans rien ouvrir. À poser dans un `role="group"` nommé. */
export function Chip({
  pressed,
  onPress,
  className,
  children,
}: {
  pressed: boolean;
  onPress: () => void;
  className?: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onPress}
      className={cn(
        "flex min-h-12 items-center justify-center gap-1.5 rounded-full px-4 text-base transition-[background-color,scale] active:scale-[0.97] [&_svg]:size-5",
        pressed ? "bg-accent-soft font-semibold shadow-[inset_0_0_0_2px_var(--accent)]" : "bg-soft hover:bg-hover",
        className,
      )}
    >
      {children}
    </button>
  );
}
