import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";

import { failureText } from "@/api/client";
import { addProgress, removeProgress, type ProgressPoint, type Project } from "@/api/projects";
import { Button } from "@/components/ui/button";
import { Fold, Group, List, RowButton, RowOpen } from "@/components/ui/list";
import { Sheet } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { SpokenForm } from "@/features/speech/SpokenForm";
import { daysBetween, localDay, longDate, shortDay } from "@/lib/format";
import { todayQuery } from "@/lib/queries";

import { useRefresh } from "./shared";

const MAX = 500; // la limite du serveur
const SAY = "Dire où j'en suis";

type Open = (point: ProgressPoint) => void;

/**
 * Où j'en suis (D-AG) : le dernier point et sa date, et de quoi en noter un autre. Il vient après la
 * prochaine étape, qui reste ce qu'on voit d'abord ; une seule ligne tant que rien n'est noté.
 */
export function ProgressBlock({ project, onOpen }: { project: Project; onOpen: Open }) {
  const [last] = project.progress;
  const [writing, setWriting] = useState(false);
  // Gardé une fois la feuille fermée : une longue dictée ne se perd pas.
  const [text, setText] = useState("");
  const say = (
    <RowButton
      onClick={() => {
        setWriting(true);
      }}
    >
      <Plus aria-hidden="true" />
      {SAY}
    </RowButton>
  );
  return (
    <>
      {last ? (
        <Group title="Où j'en suis">
          <List label="Où j'en suis">
            <PointRow point={last} onOpen={onOpen} />
            {say}
          </List>
        </Group>
      ) : (
        <List>{say}</List>
      )}
      <Dialog.Root open={writing} onOpenChange={setWriting}>
        <Sheet title={SAY} hideTitle keeps>
          <ProgressForm
            projectId={project.id}
            text={text}
            onText={setText}
            onDone={() => {
              setWriting(false);
              setText("");
            }}
          />
        </Sheet>
      </Dialog.Root>
    </>
  );
}

/** Les points précédents, repliés, en bas avec ce qui est terminé : l'histoire du projet. */
export function PastProgress({ points, onOpen }: { points: ProgressPoint[]; onOpen: Open }) {
  return (
    <Fold title="Où j'en étais" count={points.length}>
      {points.map((point) => (
        <PointRow key={point.id} point={point} onOpen={onOpen} />
      ))}
    </Fold>
  );
}

function PointRow({ point, onOpen }: { point: ProgressPoint; onOpen: Open }) {
  // Le jour et le fuseau viennent du serveur ; sans eux, la date de l'appareil, en entier.
  const today = useQuery(todayQuery).data;
  const day = localDay(point.created_at, today?.timezone);
  const when = shortDay(day, today && daysBetween(today.day, day));
  return (
    <RowOpen
      detail={when.charAt(0).toUpperCase() + when.slice(1)}
      onClick={() => {
        onOpen(point);
      }}
    >
      {point.text}
    </RowOpen>
  );
}

function ProgressForm({
  projectId,
  text,
  onText,
  onDone,
}: {
  projectId: string;
  text: string;
  onText: (words: string) => void;
  onDone: () => void;
}) {
  const refresh = useRefresh();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Au clavier le champ s'arrête à la limite ; une dictée peut la dépasser.
  const extra = text.trim().length - MAX;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await addProgress(projectId, text.trim());
      onDone();
      void refresh();
    } catch (failure) {
      setError(failureText(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <SpokenForm
      label="Où en es-tu ?"
      max={MAX}
      text={text}
      onText={onText}
      error={error}
      onError={setError}
      busy={busy}
      ready={text.trim() !== "" && extra <= 0}
      onSubmit={() => {
        void submit();
      }}
    >
      {extra > 0 && (
        <p role="status" className="text-sm text-danger">
          {extra === 1 ? "1 caractère de trop." : `${String(extra)} caractères de trop.`} Raccourcis, ou raconte-le à Lorakus
          dans une conversation : il résume.
        </p>
      )}
    </SpokenForm>
  );
}

/** Un point touché : tout son texte. Il ne se modifie pas ; noté par erreur, il se supprime. */
export function AboutPoint({ point, onDone }: { point: ProgressPoint; onDone: () => void }) {
  const refresh = useRefresh();
  const timezone = useQuery(todayQuery).data?.timezone;
  const [removing, setRemoving] = useState(false);
  return (
    <Sheet title="Où j'en suis" hideTitle>
      {/* Jusqu'à 500 caractères : du texte, pas un titre. */}
      <p className="text-lg leading-7 font-medium [overflow-wrap:anywhere]">{point.text}</p>
      <p className="mt-1.5 text-ink-muted">Noté {longDate(localDay(point.created_at, timezone))}.</p>
      <Button
        variant="danger-quiet"
        className="mt-6 w-full"
        onClick={() => {
          setRemoving(true);
        }}
      >
        Supprimer
      </Button>
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title="Supprimer ce point ?"
        description="Il disparaît pour de bon. Les étapes du projet ne changent pas."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await removeProgress(point.id);
          onDone();
          void refresh();
        }}
      />
    </Sheet>
  );
}
