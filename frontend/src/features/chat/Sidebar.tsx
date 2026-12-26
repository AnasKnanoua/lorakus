import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "@tanstack/react-router";
import { PanelLeftClose, Settings, SquarePen } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { groupByRecency } from "@/lib/dates";
import { displayTitle } from "@/lib/titles";
import { conversationsQuery, factsQuery } from "@/lib/queries";
import { NAV_ITEMS, sidebarPlace } from "@/navigation";

/** Conversations affichees d'abord ; « Afficher plus » en ajoute autant. */
const PAGE = 25;

/*
 * Une ligne de la barre laterale (docs/frontend.md, « Navigation ») : forme de pilule, 40 px de
 * haut a la souris et 48 au doigt (tablette). L'icone (20 px) et le texte des conversations commencent au meme
 * bord gauche, comme les titres de section : une seule ligne de lecture verticale.
 */
const ROW =
  "flex h-10 items-center gap-3 rounded-full px-3 text-base text-ink-muted pointer-coarse:h-12 transition-colors duration-150 hover:bg-hover hover:text-ink";
const HERE = "bg-hover !text-ink font-medium";
const ACTIVE = { className: HERE, "aria-current": "page" } as const;

/**
 * Barre laterale de l'ordinateur, en trois etages stables (docs/frontend.md, « Navigation ») :
 * 1. action principale (nouvelle conversation) et destinations (src/navigation.ts) ;
 * 2. conversations, groupees par anciennete, seule partie qui defile ;
 * 3. Réglages.
 */
export function Sidebar({ onCollapse }: { onCollapse: () => void }) {
  const conversations = useQuery(conversationsQuery);
  const facts = useQuery(factsQuery);
  const path = useLocation({ select: (l) => l.pathname });
  const place = sidebarPlace(path);
  /** Mémoire allume Réglages, Idées allume Mes choses : on sait toujours où l'on est. */
  const row = (to: string) =>
    ({ activeProps: {}, className: cn(ROW, to === place && HERE), "aria-current": to === path ? "page" : to === place ? "true" : undefined }) as const;
  const [shown, setShown] = useState(PAGE);
  const pending = facts.data?.filter((f) => f.status === "proposed").length ?? 0;
  const all = conversations.data ?? [];
  const groups = groupByRecency(all.slice(0, shown), (c) => c.updated_at);
  return (
    <nav aria-label="Navigation principale" className="flex h-full flex-col bg-surface">
      <div className="flex h-14 shrink-0 items-center pr-2 pl-5">
        <span className="flex-1 text-lg font-semibold">Lorakus</span>
        <Button variant="quiet" size="icon" aria-label="Masquer la barre latérale" onClick={onCollapse}>
          <PanelLeftClose aria-hidden="true" />
        </Button>
      </div>

      <div className="flex flex-col gap-0.5 px-2 pt-1 pb-2">
        {/* Action principale : seule ligne avec un fond permanent. */}
        <Link to="/nouvelle" className={`${ROW} mb-1 bg-raised font-medium text-ink hover:bg-hover`}>
          <SquarePen aria-hidden="true" className="size-5" />
          Nouvelle conversation
        </Link>
        {NAV_ITEMS.map((item) => (
          <Link key={item.id} to={item.to} {...row(item.to)}>
            <item.icon aria-hidden="true" className="size-5" />
            {item.label}
          </Link>
        ))}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-4">
        {groups.map((group) => (
          <section key={group.label} aria-label={group.label} className="pt-5 first:pt-2">
            <h2 className="px-3 pb-1 text-xs font-medium text-ink-muted">{group.label}</h2>
            <ul className="flex flex-col gap-px">
              {group.items.map((c) => (
                <li key={c.id}>
                  <Link
                    to="/c/$conversationId"
                    params={{ conversationId: c.id }}
                    title={c.title}
                    className="flex h-10 items-center rounded-full px-3 text-sm pointer-coarse:h-12 text-ink-muted transition-colors duration-150 hover:bg-hover hover:text-ink"
                    activeProps={ACTIVE}
                  >
                    <span className="truncate">{displayTitle(c.title)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
        {all.length > shown && (
          <button
            type="button"
            onClick={() => {
              setShown((n) => n + PAGE);
            }}
            className="mt-1 flex h-10 w-full pointer-coarse:h-12 items-center rounded-full px-3 text-left text-sm text-ink-muted transition-colors hover:bg-hover hover:text-ink"
          >
            Afficher plus ({all.length - shown})
          </button>
        )}
        {conversations.data?.length === 0 && (
          <p className="px-3 pt-4 text-sm text-ink-muted">Aucune conversation pour l'instant.</p>
        )}
      </div>

      {/* Mémoire, notifications, données et déconnexion : dans Réglages, comme sur le téléphone. */}
      <div className="shrink-0 px-2 pt-1 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <Link to="/reglages" {...row("/reglages")}>
          <Settings aria-hidden="true" className="size-5" />
          <span className="flex-1">Réglages</span>{" "}
          {pending > 0 && <span className="text-sm">{pending} à confirmer</span>}
        </Link>
      </div>
    </nav>
  );
}
