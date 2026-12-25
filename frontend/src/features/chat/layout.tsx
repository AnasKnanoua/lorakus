import { Link, useRouterState } from "@tanstack/react-router";
import { ChevronLeft, PanelLeftOpen, SquarePen } from "lucide-react";
import { createContext, useContext, type ReactNode } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { parentOf } from "@/navigation";

/** Etat partage de la mise en page : barre laterale repliee (ordinateur) et « Noter une idée ». */
export interface LayoutState {
  sidebarCollapsed: boolean;
  expandSidebar: () => void;
  /** Ouvre « Noter une idée », le bouton toujours visible (features/capture). */
  openCapture: () => void;
}

export const LayoutContext = createContext<LayoutState>({
  sidebarCollapsed: false,
  expandSidebar: () => undefined,
  openCapture: () => undefined,
});

/**
 * Barre du haut. Sur telephone : le retour, puis le contenu propre a l'ecran ; absente quand il
 * n'y a ni l'un ni l'autre. Sur ordinateur : reouverture de la barre laterale et nouvelle
 * conversation quand elle est repliee. `back={false}` : la page a deja son retour a cote de son
 * titre (components/ui/page.tsx).
 */
export function TopBar({
  children,
  actions,
  back = true,
}: {
  children?: ReactNode;
  actions?: ReactNode;
  back?: boolean;
}) {
  const { sidebarCollapsed, expandSidebar } = useContext(LayoutContext);
  const path = useRouterState({ select: (state) => state.location.pathname });
  const parent = back ? parentOf(path) : undefined;
  const empty = !parent && !children && !actions;
  return (
    <header
      className={cn("relative z-10 flex min-h-14 shrink-0 items-center gap-1 px-2 sm:px-3", empty && "hidden lg:flex")}
    >
      {parent && (
        <Link
          to={parent.to}
          aria-label={`Retour à ${parent.label}`}
          className="flex h-12 min-w-12 items-center gap-0.5 rounded-full pr-2 pl-1.5 text-accent lg:hidden"
        >
          <ChevronLeft aria-hidden="true" className="size-7" />
          {!children && parent.label}
        </Link>
      )}
      {sidebarCollapsed && (
        <div className="hidden items-center gap-1 lg:flex">
          <Button variant="quiet" size="icon" aria-label="Afficher la barre latérale" onClick={expandSidebar}>
            <PanelLeftOpen aria-hidden="true" />
          </Button>
          <Link
            to="/nouvelle"
            aria-label="Nouvelle conversation"
            className={buttonVariants({ variant: "quiet", size: "icon" })}
          >
            <SquarePen aria-hidden="true" />
          </Link>
        </div>
      )}
      <div className="min-w-0 flex-1 px-1">{children}</div>
      {actions}
    </header>
  );
}
