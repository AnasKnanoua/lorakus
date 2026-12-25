import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronLeft } from "lucide-react";

import { TopBar } from "@/features/chat/layout";
import { factsQuery } from "@/lib/queries";

const ROW =
  "flex min-h-14 items-center justify-between gap-3 rounded-2xl px-3 text-md font-medium text-ink transition-colors hover:bg-hover";

/** Réglages (D-Z) : les mêmes noms que les pages ouvertes, rien d'autre. */
export function SettingsScreen() {
  const facts = useQuery(factsQuery);
  const pending = facts.data?.filter((f) => f.status === "proposed").length ?? 0;
  return (
    <>
      <TopBar />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="page-enter mx-auto flex max-w-2xl flex-col px-5 pb-8 sm:px-6">
          <Link
            to="/mes-choses"
            className="-ml-1 flex min-h-12 w-fit items-center gap-1 pr-4 text-base font-medium text-ink-muted hover:text-ink"
          >
            <ChevronLeft aria-hidden="true" className="size-5" />
            Mes choses
          </Link>
          <h1 className="pb-4 text-2xl font-semibold">Réglages</h1>
          <ul className="-mx-3 flex flex-col gap-1">
            <li>
              <Link to="/notifications" className={ROW}>
                Notifications
              </Link>
            </li>
            <li>
              <Link to="/memoire" className={ROW}>
                Mémoire
                {pending > 0 && <span className="text-sm text-accent">{pending} à confirmer</span>}
              </Link>
            </li>
            <li>
              <Link to="/calendriers" className={ROW}>
                Calendriers
              </Link>
            </li>
            <li>
              <Link to="/donnees" className={ROW}>
                Mes données
              </Link>
            </li>
          </ul>
        </div>
      </div>
    </>
  );
}
