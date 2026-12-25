import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useContext, useState } from "react";

import { ApiError } from "@/api/client";
import { answerReminder } from "@/api/notifications";
import type { NextTask } from "@/api/planning";
import { Button, buttonVariants } from "@/components/ui/button";
import { LayoutContext } from "@/features/chat/layout";
import { cn } from "@/lib/cn";
import { duration } from "@/lib/format";
import { nextQuery } from "@/lib/queries";

import { DayLink, Failure, Finishing, MAIN, Panel, SIDE } from "./parts";

/**
 * « Quoi faire ? » (PR 65b) : une seule chose à la fois, choisie par le serveur : d'abord le plan
 * de Ma journée, puis la règle des rappels. « Autre chose » passe à la suivante sans rien enregistrer.
 */
export function WhatNext() {
  const next = useQuery(nextQuery);
  const [skipped, setSkipped] = useState<readonly string[]>([]);
  // La tâche affichée : une relecture de la liste la met à jour, sans jamais la remplacer.
  const [shown, setShown] = useState<NextTask | null>(null);
  // Le bouton touché a disparu : le focus va au nouveau titre.
  const [moved, setMoved] = useState(false);

  const fresh = shown === null ? undefined : next.data?.find((t) => t.id === shown.id);
  const task = fresh ?? shown;
  if (task === null && next.isFetching) {
    return (
      <p className="text-ink-faint" aria-busy="true">
        Chargement…
      </p>
    );
  }
  if (task === null && next.data === undefined) {
    return (
      <div className="flex flex-col gap-5">
        <p role="alert" className="text-md text-danger">
          Impossible de choisir une tâche. Vérifie ta connexion.
        </p>
        <Button className={MAIN} onClick={() => void next.refetch()}>
          Réessayer
        </Button>
      </div>
    );
  }
  if (task === null) {
    const first = next.data?.find((t) => !skipped.includes(t.id));
    if (first) {
      setShown(first);
      return null;
    }
  }
  if (task) {
    return (
      <Suggestion
        key={task.id}
        task={task}
        moved={moved}
        onOther={() => {
          setShown(null);
          setMoved(true);
          setSkipped((ids) => [...ids, task.id]);
        }}
      />
    );
  }
  if (next.data?.length) {
    return (
      <Panel title="Rien de plus pressé pour l'instant." moved>
        <Button
          className={MAIN}
          onClick={() => {
            setSkipped([]);
          }}
        >
          Revoir depuis le début
        </Button>
        <DayLink />
      </Panel>
    );
  }
  return <Nothing moved={moved} />;
}

function Suggestion({
  task,
  moved,
  onOther,
}: {
  task: NextTask;
  moved: boolean;
  onOther: () => void;
}) {
  const queryClient = useQueryClient();
  const [step, setStep] = useState<"asked" | "started" | "finished" | "gone">("asked");
  const [finishing, setFinishing] = useState(false);
  const [silenced, setSilenced] = useState(false);
  const [back, setBack] = useState(false);
  const start = useMutation({
    // Commencer fait taire le rappel de cette tâche ; sans rappel, rien à enregistrer. La liste
    // est relue d'abord : le rappel a pu naître pendant que l'écran restait ouvert.
    mutationFn: async () => {
      const now = await queryClient.query({ ...nextQuery, staleTime: 0, retry: false });
      const signal = (now.find((t) => t.id === task.id) ?? task).signal_id;
      if (signal !== null) await answerReminder(signal, "close");
      return signal !== null;
    },
    onSuccess: async (closed) => {
      setSilenced(closed);
      setStep("started");
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
  const finishButton = (className: string, variant: "primary" | "secondary") => (
    <Button
      variant={variant}
      className={className}
      disabled={start.isPending}
      onClick={() => {
        setFinishing(true);
      }}
    >
      J'ai fini
    </Button>
  );

  if (finishing && step !== "finished" && step !== "gone") {
    return (
      <Finishing
        task={task}
        onBack={() => {
          setFinishing(false);
          setBack(true);
        }}
        onFinished={() => {
          setStep("finished");
        }}
        onFailed={(error) => {
          // Supprimée entre-temps, dans le chat par exemple : réessayer ne servirait à rien.
          if (error instanceof ApiError && error.status === 404) setStep("gone");
        }}
      />
    );
  }
  if (step === "finished" || step === "gone") {
    return (
      <Panel title={step === "gone" ? "Cette tâche n'existe plus." : "C'est terminé. Bravo."} moved>
        <Button className={MAIN} onClick={onOther}>
          Et maintenant ?
        </Button>
        <DayLink />
      </Panel>
    );
  }
  if (step === "started") {
    return (
      <Panel title="C'est parti." moved>
        <p className="text-md text-ink-muted [overflow-wrap:anywhere]">
          {task.title}. {silenced && "Plus de notification pour ce rappel. "}Tu peux fermer Lorakus.
        </p>
        {finishButton(MAIN, "primary")}
        <DayLink />
      </Panel>
    );
  }
  return (
    <Panel title={task.title} moved={moved || back}>
      <div className="flex flex-col gap-1 text-md text-ink-muted [overflow-wrap:anywhere]">
        {/* Pas pour maintenant : l'heure du plan, écrite par le serveur. */}
        {task.planned !== null && <p>{task.planned}</p>}
        {task.part_of !== null && <p>Étape de « {task.part_of} ».</p>}
        <p>
          <span className={task.overdue ? "text-danger" : undefined}>{task.reason}</span>
          {task.estimate_minutes !== null && ` Environ ${duration(task.estimate_minutes)}.`}
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <Button
          className={MAIN}
          disabled={start.isPending}
          onClick={() => {
            start.mutate();
          }}
        >
          Je commence
        </Button>
        <div className="flex gap-2">
          <Button variant="secondary" className={SIDE} disabled={start.isPending} onClick={onOther}>
            Autre chose
          </Button>
          {finishButton(SIDE, "secondary")}
        </div>
      </div>
      {start.isError && <Failure />}
      <DayLink />
    </Panel>
  );
}

/** Aucune tâche ouverte : de quoi en noter une, là où elle se note aujourd'hui. */
function Nothing({ moved }: { moved: boolean }) {
  const { openCapture } = useContext(LayoutContext);
  const other = cn(buttonVariants({ variant: "secondary" }), SIDE);
  return (
    <Panel title="Rien à faire pour l'instant." moved={moved}>
      <p className="text-md text-ink-muted">Aucune tâche ouverte. Quelque chose en tête ? Note-le.</p>
      <div className="flex flex-col gap-2">
        <Button className={MAIN} onClick={openCapture}>
          Noter une idée
        </Button>
        <div className="flex gap-2">
          <Link to="/academic" className={other}>
            Un devoir
          </Link>
          <Link to="/projets" className={other}>
            Un projet
          </Link>
        </div>
      </div>
      <DayLink />
    </Panel>
  );
}
