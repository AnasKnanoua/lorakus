import { Link, type LinkProps } from "@tanstack/react-router";
import { ChevronRight, type LucideIcon } from "lucide-react";
import { useId, type ButtonHTMLAttributes, type ReactNode } from "react";

import { cn } from "@/lib/cn";

/**
 * La forme de base de « Listes » (D-AC) : un titre, une carte arrondie, des lignes séparées par un
 * trait fin, et au besoin une phrase d'aide sous la carte. Comme Réglages et Rappels.
 */

/** Un groupe : son titre au-dessus, son aide en dessous, le contenu entre les deux. */
export function Group({ title, help, children }: { title: string; help?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="px-4 pb-2.5 text-lg font-bold">
        {title}
      </h2>
      {children}
      {help && <div className="px-4 pt-2.5 text-sm text-ink-muted">{help}</div>}
    </section>
  );
}

/** Une carte : texte libre, ou un petit formulaire. */
export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("rounded-card bg-raised p-4", className)}>{children}</div>;
}

/** La carte d'une liste. `label` : nom lu par un lecteur d'écran. */
export function List({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <ul aria-label={label} className="overflow-hidden rounded-card bg-raised">
      {children}
    </ul>
  );
}

// Le trait commence où commence le texte, et jamais au-dessus de la première ligne.
const ROW =
  "relative flex min-h-15 items-center before:absolute before:inset-x-0 before:left-4 before:top-0 before:h-px before:bg-line first:before:hidden";

/** Une ligne : ce que c'est, un détail en gris dessous, et au plus une action à droite. */
export function Row({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return (
    <li className={ROW}>
      <span className="min-w-0 flex-1 py-2.5 pr-4 pl-4">
        <span className="block font-medium [overflow-wrap:anywhere]">{title}</span>
        {detail && <span className="mt-0.5 block text-sm text-ink-muted">{detail}</span>}
      </span>
      {action && <span className="shrink-0 pr-1.5">{action}</span>}
    </li>
  );
}

/** La couleur d'une sorte de chose, la même partout. Jamais seule : son mot est à côté. */
const KINDS = {
  accent: "bg-accent",
  course: "bg-kind-course",
  project: "bg-kind-project",
  idea: "bg-kind-idea",
  revision: "bg-kind-revision",
  alert: "bg-kind-alert",
  plain: "bg-kind-plain",
} as const;
export type Kind = keyof typeof KINDS;

/** L'icône blanche dans son rond de couleur. */
export function Badge({ kind, icon: Icon }: { kind: Kind; icon: LucideIcon }) {
  return (
    <span aria-hidden="true" className={cn("grid size-8.5 shrink-0 place-items-center rounded-full text-kind-ink", KINDS[kind])}>
      <Icon className="size-[19px]" />
    </span>
  );
}

/** Une ligne qui ouvre une page ; la flèche seulement avec une icône : dans une longue liste, elle ne dit rien. */
export function RowLink({
  badge,
  detail,
  children,
  ...props
}: Pick<LinkProps, "to" | "params"> & { badge?: { kind: Kind; icon: LucideIcon }; detail?: string | undefined; children: string }) {
  return (
    <li className={cn(ROW, badge && "before:left-16")}>
      <Link
        {...props}
        className="flex min-h-15 min-w-0 flex-1 items-center gap-3.5 py-2 pr-3 pl-4 transition-colors hover:bg-hover focus-visible:-outline-offset-3"
      >
        {badge && <Badge {...badge} />}
        <span className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">{children}</span>{" "}
        {detail && <span className="shrink-0 text-sm text-ink-muted">{detail}</span>}
        {badge && <ChevronRight aria-hidden="true" className="size-6 shrink-0 text-ink-muted opacity-60" />}
      </Link>
    </li>
  );
}

/** Une ligne qui est elle-même l'action : bleue, ou rouge si elle supprime. */
export function RowButton({
  tone = "accent",
  children,
  ...props
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> & { tone?: "accent" | "danger" }) {
  return (
    <li className={ROW}>
      <button
        type="button"
        className={cn(
          "flex min-h-15 w-full items-center gap-3 px-4 text-left font-medium transition-colors hover:bg-background focus-visible:-outline-offset-3 disabled:opacity-40 [&_svg]:size-6 [&_svg]:shrink-0",
          tone === "danger" ? "text-danger" : "text-accent",
        )}
        {...props}
      >
        {children}
      </button>
    </li>
  );
}
