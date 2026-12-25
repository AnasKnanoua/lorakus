import { Link, useRouterState } from "@tanstack/react-router";
import { ChevronLeft } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/cn";
import { parentOf } from "@/navigation";

/** Au-delà, un titre (le nom d'un projet) prendrait plus de deux lignes en grand. */
const LONG_TITLE = 36;

/**
 * Une page qui défile, avec son grand titre dans le contenu, et le retour à côté s'il y a une page
 * au-dessus. Le bas laisse passer la dernière ligne au-dessus du bouton « Noter » : rien ne se
 * cache dessous.
 */
export function Page({ title, lead, children }: { title: string; lead?: ReactNode; children: ReactNode }) {
  const parent = parentOf(useRouterState({ select: (state) => state.location.pathname }));
  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
      <div className="page-enter mx-auto flex min-h-full max-w-2xl flex-col gap-7 px-4 pb-28 sm:px-6">
        <header className="-mb-2 flex items-start pt-5 lg:pt-2">
          {parent && (
            <Link
              to={parent.to}
              aria-label={`Retour à ${parent.label}`}
              className="-mt-1 -ml-3.5 grid size-12 shrink-0 place-items-center rounded-full text-accent"
            >
              <ChevronLeft aria-hidden="true" className="size-7" />
            </Link>
          )}
          <div className="min-w-0 flex-1">
            <h1 className={cn("font-bold text-balance [overflow-wrap:anywhere]", title.length > LONG_TITLE ? "text-xl" : "text-2xl")}>{title}</h1>
            {lead && <div className="mt-1 text-ink-muted">{lead}</div>}
          </div>
        </header>
        {children}
      </div>
    </div>
  );
}
