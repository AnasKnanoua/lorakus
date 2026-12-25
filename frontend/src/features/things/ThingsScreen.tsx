import { useQuery } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import { SlidersHorizontal } from "lucide-react";

import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { assessmentsQuery, ideasQuery, projectsQuery, revisionQuery } from "@/lib/queries";

/** « 18 h », « 18 h 30 ». */
function hour(time: string): string {
  const [hours = "", minutes = ""] = time.split(":");
  return `${String(Number(hours))} h${minutes === "00" ? "" : ` ${minutes}`}`;
}

/**
 * Mes choses (D-Z) : quatre blocs de couleur, un par type, et Réglages. Chaque bloc ouvre la
 * page qui existe déjà. Un nombre absent (module désactivé, lecture ratée) n'empêche pas d'y
 * aller : c'est cette page qui dit pourquoi, et comment l'activer.
 */
export function ThingsScreen() {
  const homework = useQuery(assessmentsQuery("open"));
  const projects = useQuery(projectsQuery("active"));
  const ideas = useQuery(ideasQuery("inbox"));
  const revision = useQuery(revisionQuery);
  return (
    <>
      <TopBar />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="page-enter mx-auto flex max-w-2xl flex-col px-5 pb-8 sm:px-6">
          <h1 className="pt-2 pb-6 text-2xl font-semibold">Mes choses</h1>
          <div className="grid grid-cols-2 gap-3">
            <Tile to="/academic" color="bg-homework" count={homework.data?.length} one="Devoir" many="Devoirs" />
            <Tile to="/projets" hash="en-cours" color="bg-project" count={projects.data?.length} one="Projet" many="Projets" />
            <Tile to="/projets" color="bg-idea" count={ideas.data?.length} one="Idée" many="Idées" />
            <Tile
              to="/revisions"
              color="bg-revision"
              count={revision.data?.enabled ? hour(revision.data.remind_at) : undefined}
              one="Révision"
              many="Révision"
            />
          </div>
          <Link
            to="/reglages"
            className="mt-4 flex min-h-14 items-center gap-3 rounded-2xl px-3 text-md font-medium text-ink transition-colors hover:bg-hover"
          >
            <SlidersHorizontal aria-hidden="true" className="size-5" />
            Réglages
          </Link>
        </div>
      </div>
    </>
  );
}

function Tile({
  to,
  hash,
  color,
  count,
  one,
  many,
}: {
  to: NonNullable<LinkProps["to"]>;
  hash?: string;
  color: string;
  count: number | string | undefined;
  one: string;
  many: string;
}) {
  return (
    <Link
      to={to}
      {...(hash ? { hash } : {})}
      className={cn(
        "flex min-h-36 flex-col justify-between rounded-3xl p-4 text-kind-ink transition-transform duration-150 active:scale-[0.97]",
        color,
      )}
    >
      <span className="text-[2.5rem] leading-none font-medium tracking-[-0.03em] tabular-nums">{count}</span>{" "}
      <span className="text-lg font-semibold">{count === 1 ? one : many}</span>
    </Link>
  );
}
