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
 * « Quoi faire ? » (PR 65b) : une seule chose à la fois, choisie par le serveur avec la règle
 * des rappels. « Autre chose » passe à la suivante sans rien enregistrer.
 */
export function WhatNext() {
  const next = useQuery(nextQuery);
  const [skipped, setSkipped] = useState<readonly string[]>([]);
  // La tâche à laquelle il a répondu : une relecture de la liste ne la remplace pas à l'écran.
  const [held, setHeld] = useState<NextTask | null>(null);
  // Le bouton touché a disparu : le focus va au nouveau titre.
  const [moved, setMoved] = useState(false);

  if (held === null && next.isPending) {
    return (
      <p className="text-ink-faint" aria-busy="true">
        Chargement…
      </p>
    );
  }
  if (held === null && next.data === undefined) {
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
  const task = held ?? next.data?.find((t) => !skipped.includes(t.id));
  if (task) {
    return (
      <Suggestion
        key={task.id}
        task={task}
        moved={moved}
        onHold={() => {
          setHeld(task);
        }}
        onOther={() => {
          setHeld(null);
          setMoved(true);
          setSkipped((ids) => [...ids, task.id]);
        }}
      />
    );
  }
  if (next.data?.length) {
    return (
      <Panel title="C'est tout ce que j'ai à te proposer." moved>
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
  onHold,
  onOther,
}: {
  task: NextTask;
  moved: boolean;
  onHold: () => void;
  onOther: () => void;
}) {
  const queryClient = useQueryClient();
  const [step, setStep] = useState<"asked" | "started" | "finishing" | "finished" | "gone">("asked");
  const [back, setBack] = useState(false);
  const start = useMutation({
    // Commencer fait taire le rappel de cette tâche ; sans rappel, rien à enregistrer.
    mutationFn: async () => {
      if (task.signal_id !== null) await answerReminder(task.signal_id, "close");
    },
    onSuccess: async () => {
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
        onHold();
        setStep("finishing");
      }}
    >
      J'ai fini
    </Button>
  );

  if (step === "finishing") {
    return (
      <Finishing
        task={task}
        onBack={() => {
          setStep("asked");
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
          {task.title}. {task.signal_id !== null && "Son rappel ne sonnera plus. "}Tu peux fermer Lorakus.
        </p>
        {finishButton(MAIN, "primary")}
        <DayLink />
      </Panel>
    );
  }
  return (
    <Panel title={task.title} moved={moved || back}>
      <div className="flex flex-col gap-1 text-md text-ink-muted [overflow-wrap:anywhere]">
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
            onHold();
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
