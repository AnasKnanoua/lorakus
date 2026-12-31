import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { failureText } from "@/api/client";
import { ProjectsDisabledError, enableProjects, type Project, type ProjectTask } from "@/api/projects";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/list";

/** Clavier ouvert sur un petit téléphone, l'erreur serait sous le bord de la feuille. */
const reveal = (line: HTMLElement | null) => {
  line?.scrollIntoView({ block: "nearest" });
};

export function Alert({ error }: { error: unknown }) {
  return error ? (
    <p ref={reveal} role="alert" className="text-sm text-danger">
      {failureText(error)}
    </p>
  ) : null;
}

export function useRefresh() {
  const queryClient = useQueryClient();
  // « Ma journée » n'a rien à relire ici : elle se recharge à chaque ouverture.
  return () => queryClient.invalidateQueries({ queryKey: ["projects"] });
}

/** Les étapes ouvertes, la plus pressée d'abord ; sans date, dans l'ordre où elles ont été écrites. */
export function openSteps(project: Project): ProjectTask[] {
  const last = "9999";
  return project.tasks
    .filter((t) => t.status === "open")
    .sort((a, b) => (a.due_on ?? last).localeCompare(b.due_on ?? last));
}

/** Le même début pour Projets, un projet et Idées : à activer, en lecture, en panne, ou le contenu. */
export function Loaded<T>({
  query,
  what,
  children,
}: {
  query: ReturnType<typeof useQuery<T>>;
  /** « tes projets », « tes idées ». */
  what: string;
  children: (data: T) => ReactNode;
}) {
  if (query.error instanceof ProjectsDisabledError) return <EnableProjects />;
  if (query.data !== undefined) return children(query.data);
  if (query.isError) {
    return (
      <p role="alert" className="text-danger">
        Impossible de charger {what}. Réessaie dans un instant.
      </p>
    );
  }
  return (
    <p className="text-ink-muted" aria-busy="true">
      Chargement…
    </p>
  );
}

function EnableProjects() {
  const refresh = useRefresh();
  const enable = useMutation({ mutationFn: enableProjects, onSuccess: refresh });
  return (
    <Card>
      <h2 className="text-lg font-bold">Active les projets</h2>
      <p className="mt-1 text-ink-muted">Une seule fois. Tu pourras noter tes idées et suivre tes projets.</p>
      <Button
        className="mt-4 w-full"
        disabled={enable.isPending}
        onClick={() => {
          enable.mutate();
        }}
      >
        Activer
      </Button>
      {enable.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          L'activation a échoué. Réessaie dans un instant.
        </p>
      )}
    </Card>
  );
}
