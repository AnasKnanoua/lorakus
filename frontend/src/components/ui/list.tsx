import { Link, type LinkProps } from "@tanstack/react-router";
import { Check, ChevronDown, ChevronRight, type LucideIcon } from "lucide-react";
import { useId, type ButtonHTMLAttributes, type ReactNode } from "react";

import { cn } from "@/lib/cn";

/**
 * La forme de base de « Listes » (D-AC) : un titre, une carte arrondie, des lignes séparées par un
 * trait fin, et au besoin une phrase d'aide sous la carte. Comme Réglages et Rappels.
 */

/** Un groupe : son titre au-dessus, son aide en dessous, le contenu entre les deux. */
export function Group({
  title,
  tone,
  help,
  children,
}: {
  title: string;
  tone?: "danger";
  help?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className={cn("px-4 pb-2.5 text-lg font-bold", tone && "text-danger")}>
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
export function Row({
  title,
  detail,
  dot,
  action,
}: {
  title: string;
  detail?: string;
  /** Sa couleur, celle de ses lignes ailleurs dans la page. */
  dot?: Kind | undefined;
  action?: ReactNode;
}) {
  return (
    <li className={ROW}>
      {dot && <span aria-hidden="true" className={cn("ml-4 size-3 shrink-0 rounded-full", KINDS[dot])} />}
      <span className="min-w-0 flex-1 py-2.5 pr-4 pl-4">
        <span className="block font-medium [overflow-wrap:anywhere]">{title}</span>
        {detail && <span className="mt-0.5 block text-sm text-ink-muted">{detail}</span>}
      </span>
      {action && <span className="shrink-0 pr-1.5">{action}</span>}
    </li>
  );
}

/** La couleur d'une sorte de chose, la même partout. Jamais seule : son mot est à côté. */
export const KINDS = {
  accent: "bg-accent",
  course: "bg-kind-course",
  project: "bg-kind-project",
  idea: "bg-kind-idea",
  revision: "bg-kind-revision",
  alert: "bg-kind-alert",
  plain: "bg-kind-plain",
} as const;
export type Kind = keyof typeof KINDS;

/** L'icône dans son rond de couleur. */
export function Badge({ kind, icon: Icon }: { kind: Kind; icon: LucideIcon }) {
  return (
    <span aria-hidden="true" className={cn("grid size-8.5 shrink-0 place-items-center rounded-full text-kind-ink", KINDS[kind])}>
      <Icon className="!size-[19px]" />
    </span>
  );
}

/** Une ligne qui ouvre une page. Son détail est dessous, et rien n'est à droite : le bouton « Noter »
 * flotte de ce côté et ne doit rien cacher. */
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
        className="flex min-h-15 min-w-0 flex-1 items-center gap-3.5 px-4 py-2 transition-colors hover:bg-hover focus-visible:-outline-offset-3"
      >
        {badge && <Badge {...badge} />}
        <span className="min-w-0 flex-1">
          <span className="block font-medium [overflow-wrap:anywhere]">{children}</span>{" "}
          {detail && <span className="block text-sm text-ink-muted">{detail}</span>}
        </span>
      </Link>
    </li>
  );
}

const PRESSED = "min-h-15 w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-hover focus-visible:-outline-offset-3";

/** Une ligne qui ouvre une feuille : le texte, coupé à trois lignes ; la feuille dit tout. */
export function RowOpen({
  onClick,
  detail,
  late = false,
  children,
}: {
  onClick: () => void;
  detail?: string;
  /** Le détail dit que quelque chose ne va pas. */
  late?: boolean;
  children: string;
}) {
  return (
    <li className={ROW}>
      <button type="button" className={cn("block", PRESSED)} onClick={onClick}>
        <span className="line-clamp-3 font-medium [overflow-wrap:anywhere]">{children}</span>{" "}
        {detail && <span className={cn("mt-0.5 block text-sm", late ? "text-danger" : "text-ink-muted")}>{detail}</span>}
      </button>
    </li>
  );
}

/** Un réglage et sa valeur : on touche la ligne, une feuille le change. */
export function RowValue({ title, value, onClick }: { title: string; value?: string; onClick: () => void }) {
  return (
    <li className={ROW}>
      <button type="button" className={cn("flex", PRESSED)} onClick={onClick}>
        <span className="flex-1 font-medium">{title}</span>{" "}
        {value && <span className="max-w-[60%] text-right text-sm text-ink-muted">{value}</span>}
        <ChevronRight aria-hidden="true" className="-mr-1 size-6 shrink-0 text-ink-muted opacity-60" />
      </button>
    </li>
  );
}

/** Un réglage oui ou non : toute la ligne le change, tout de suite. */
export function RowSwitch({
  title,
  checked,
  disabled = false,
  onChange,
}: {
  title: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <li className={ROW}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        className={cn("flex", PRESSED)}
        onClick={() => {
          onChange(!checked);
        }}
      >
        <span className="flex-1 font-medium">{title}</span>
        <span
          aria-hidden="true"
          className={cn("h-8 w-13 shrink-0 rounded-full p-0.75 transition-colors", checked ? "bg-accent" : "bg-ink-muted")}
        >
          <span
            className={cn(
              "block size-6.5 rounded-full bg-background transition-transform",
              checked && "translate-x-5",
            )}
          />
        </span>
      </button>
    </li>
  );
}

/** Le texte d'une carte, entier : sa première ligne dit quoi, les suivantes précisent. */
function Summary({ children }: { children: string }) {
  const [what, ...details] = children.split("\n");
  return (
    <span className="block [overflow-wrap:anywhere]">
      <span className="block font-semibold">{what}</span>
      {details.length > 0 && (
        <>
          {" "}
          <span className="mt-0.5 block text-sm whitespace-pre-line text-ink-muted">{details.join("\n")}</span>
        </>
      )}
    </span>
  );
}

/** Une ligne à garder ou à écarter avant de valider la liste. Tout son texte est affiché : on valide
 * ce qu'on a lu. `error` : pourquoi le dernier essai n'a pas marché. */
export function RowCheck({
  checked,
  disabled = false,
  error,
  note,
  action,
  onChange,
  children,
}: {
  checked: boolean;
  disabled?: boolean;
  error?: string | null | undefined;
  /** En gris dessous. */
  note?: string;
  /** Un bouton rond à droite. */
  action?: ReactNode;
  onChange: (next: boolean) => void;
  children: string;
}) {
  return (
    <li className={cn(ROW, "before:left-13")}>
      <button
        type="button"
        role="checkbox"
        aria-checked={checked}
        disabled={disabled}
        className={cn("flex min-w-0", PRESSED)}
        onClick={() => {
          onChange(!checked);
        }}
      >
        <span
          aria-hidden="true"
          className={cn(
            "-ml-0.5 grid size-6.5 shrink-0 place-items-center rounded-full border-2 transition-[background-color,border-color,scale] [button:active>&]:scale-90",
            checked ? "border-accent bg-accent text-accent-ink" : "border-ink-muted",
          )}
        >
          {checked && <Check className="size-4" strokeWidth={3} />}
        </span>
        <span className="min-w-0 flex-1">
          <Summary>{children}</Summary>{" "}
          {note && <span className="mt-0.5 block text-sm text-ink-muted">{note}</span>}{" "}
          {error && <span className="mt-0.5 block text-sm text-danger">{error}</span>}
        </span>
      </button>
      {action && <span className="shrink-0 pr-1.5">{action}</span>}
    </li>
  );
}

/** La même ligne quand elle ne peut plus être gardée : pas de case, la raison, et quoi faire. */
export function RowText({
  text,
  note,
  error,
  action,
  children,
}: {
  text: string;
  note: string;
  error: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <li className={cn(ROW, "before:left-13")}>
      <div className="min-w-0 flex-1 py-2.5 pl-13">
        <div className="flex items-start">
          <div className="min-w-0 flex-1">
            <Summary>{text}</Summary>
            <p className="mt-0.5 text-sm text-ink-muted">{note}</p>
            <p className="mt-0.5 mb-2.5 text-sm text-danger">{error}</p>
          </div>
          {action && <span className="-mt-1.5 shrink-0 pr-1.5">{action}</span>}
        </div>
        <div className="pr-4">{children}</div>
      </div>
    </li>
  );
}

/** Un choix parmi d'autres, et son état en gris dessous. La place du détail est gardée tant qu'il
 * n'est pas connu : rien ne bouge quand il arrive. */
export function RowChoice({
  title,
  detail,
  active,
  disabled = false,
  onChoose,
}: {
  title: string;
  detail: string | null;
  active: boolean;
  disabled?: boolean;
  onChoose: () => void;
}) {
  return (
    <li className={cn(ROW, "before:left-13")}>
      <button type="button" aria-pressed={active} disabled={disabled} className={cn("flex", PRESSED)} onClick={onChoose}>
        <span
          aria-hidden="true"
          className={cn(
            "-ml-0.5 grid size-6.5 shrink-0 place-items-center rounded-full border-2 transition-[background-color,border-color]",
            active ? "border-accent bg-accent text-accent-ink" : "border-ink-muted",
          )}
        >
          {active && <Check className="size-4" strokeWidth={3} />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-medium">{title}</span>{" "}
          <span className="mt-0.5 block min-h-[1lh] text-sm text-ink-muted">{detail}</span>
        </span>
      </button>
    </li>
  );
}

/** La même ligne une fois décidée : ce qui a été fait prend la place de la case. */
export function RowResult({ icon, detail, children }: { icon: ReactNode; detail: string; children: string }) {
  return (
    <li className={cn(ROW, "gap-3 px-4 py-2.5 before:left-13")}>
      <span aria-hidden="true" className="-ml-0.5 grid size-6.5 shrink-0 place-items-center [&_svg]:size-5">
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <Summary>{children}</Summary>{" "}
        <span className="mt-0.5 block text-sm text-ink-muted">{detail}</span>
      </span>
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
          "flex min-h-15 w-full items-center gap-3 px-4 text-left font-medium transition-colors hover:bg-hover focus-visible:-outline-offset-3 disabled:opacity-40 [&_svg]:size-6 [&_svg]:shrink-0",
          tone === "danger" ? "text-danger" : "text-accent",
        )}
        {...props}
      >
        {children}
      </button>
    </li>
  );
}

const RINGS: Record<Kind, string> = {
  accent: "border-accent",
  course: "border-kind-course",
  project: "border-kind-project",
  idea: "border-kind-idea",
  revision: "border-kind-revision",
  alert: "border-kind-alert",
  plain: "border-kind-plain",
};

/**
 * Une chose à faire : le rond la termine (après une question), le texte l'ouvre. Un titre trop long
 * s'arrête à deux lignes et un nom de cours à une, pour que les lignes restent comparables ; la
 * feuille ouverte dit tout.
 */
export function TaskRow({
  title,
  from,
  detail,
  tag,
  late = false,
  time,
  lateTime = false,
  kind,
  onFinish,
  onOpen,
}: {
  title: string;
  /** D'où elle vient : son cours. Coupé avant le reste s'il est long. */
  from?: string | undefined;
  detail?: string | undefined;
  /** Un mot qui compte, comme « Examen ». */
  tag?: string | undefined;
  /** Écrit « en retard » à la suite. */
  late?: boolean;
  time?: string | undefined;
  lateTime?: boolean;
  kind: Kind;
  onFinish: () => void;
  onOpen: () => void;
}) {
  const parts: ReactNode[] = [];
  const add = (key: string, node: string, className: string) => {
    if (parts.length > 0) parts.push(<span key={`${key}-dot`} className="shrink-0 whitespace-pre">{" · "}</span>);
    parts.push(
      <span key={key} className={className}>
        {node}
      </span>,
    );
  };
  if (tag) add("tag", tag, "shrink-0 font-semibold text-ink");
  if (from) add("from", from, "min-w-0 truncate");
  if (detail) add("detail", detail, "shrink-0");
  if (late) add("late", "en retard", "shrink-0 text-danger");
  return (
    <li className={cn(ROW, "before:left-13")}>
      <button
        type="button"
        aria-label={`Terminer ${title}`}
        className="grid w-13 shrink-0 place-items-center self-stretch focus-visible:-outline-offset-3"
        onClick={onFinish}
      >
        <span aria-hidden="true" className={cn("size-6.5 rounded-full border-2 transition-[scale] [button:active>&]:scale-90", RINGS[kind])} />
      </button>
      <button
        type="button"
        className="flex min-h-15.5 min-w-0 flex-1 items-center text-left focus-visible:-outline-offset-3"
        onClick={onOpen}
      >
        <span className="min-w-0 flex-1 py-2.5">
          <span className="line-clamp-2 font-medium [overflow-wrap:anywhere]">{title}</span>{" "}
          {parts.length > 0 && <span className="flex text-sm text-ink-muted">{parts}</span>}
        </span>{" "}
        {time ? <RowTime late={lateTime}>{time}</RowTime> : <span className="w-4 shrink-0" />}
      </button>
    </li>
  );
}

export function RowTime({ late = false, children }: { late?: boolean; children: string }) {
  return (
    <span className={cn("shrink-0 pr-4 pl-3 text-sm tabular-nums", late ? "text-danger" : "text-ink-muted")}>
      {children}
    </span>
  );
}

/** Ce qui ne presse pas : une ligne et un nombre, ouvert d'un appui. Rien si c'est vide. */
export function Fold({
  title,
  count,
  help,
  children,
}: {
  title: string;
  count: number;
  help?: string;
  children: ReactNode;
}) {
  if (count === 0) return null;
  return (
    <details className="group overflow-hidden rounded-card bg-raised">
      <summary className="flex min-h-15 cursor-pointer list-none items-center gap-2 px-4 font-medium focus-visible:-outline-offset-3 [&::-webkit-details-marker]:hidden">
        <span className="flex-1">{title}</span> <span className="text-sm text-ink-muted tabular-nums">{count}</span>
        <ChevronDown aria-hidden="true" className="size-5 text-ink-muted transition-transform group-open:rotate-180" />
      </summary>
      {help && <p className="px-4 pb-2 text-sm text-ink-muted">{help}</p>}
      <ul aria-label={title} className="border-t border-line">
        {children}
      </ul>
    </details>
  );
}
