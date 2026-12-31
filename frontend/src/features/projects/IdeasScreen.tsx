import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useId, useState } from "react";

import { addProject, archiveIdea, removeIdea, updateIdea, type Idea } from "@/api/projects";
import { failureText } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Fold, List, Row, RowOpen } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { SpokenForm } from "@/features/speech/SpokenForm";
import { ideasQuery } from "@/lib/queries";

import { Alert, Loaded, useRefresh } from "./shared";

const MAX_NAME = 80;
const MAX_IDEA = 500; // la limite du serveur

/** Idées (PR 51, D-AC) : la liste, sans bouton à chaque ligne ; toucher une idée dit quoi en faire. */
export function IdeasScreen() {
  const inbox = useQuery(ideasQuery("inbox"));
  const archived = useQuery(ideasQuery("archived"));
  const [shown, setShown] = useState<Idea | null>(null);
  const close = () => {
    setShown(null);
  };
  return (
    <>
      <TopBar back={false} />
      <Page title="Idées">
        <Loaded query={inbox} what="tes idées">
          {(ideas) => (
            <>
              {ideas.length === 0 ? (
                <p className="px-4 text-ink-muted">Aucune idée. Note ce qui te passe par la tête.</p>
              ) : (
                <List label="Idées">
                  {ideas.map((idea) => (
                    <RowOpen
                      key={idea.id}
                      onClick={() => {
                        setShown(idea);
                      }}
                    >
                      {idea.text}
                    </RowOpen>
                  ))}
                </List>
              )}
              <Fold title="Archivées" count={archived.data?.length ?? 0}>
                {archived.data?.map((idea) => (
                  <Row key={idea.id} title={idea.text} />
                ))}
              </Fold>
            </>
          )}
        </Loaded>
        <SheetFor value={shown} onClose={close}>
          {(idea) => <IdeaSheet idea={idea} onDone={close} />}
        </SheetFor>
      </Page>
    </>
  );
}

function IdeaSheet({ idea, onDone }: { idea: Idea; onDone: () => void }) {
  const refresh = useRefresh();
  const [naming, setNaming] = useState(false);
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const archive = useMutation({
    mutationFn: () => archiveIdea(idea.id),
    onSuccess: async () => {
      onDone();
      await refresh();
    },
  });
  if (naming) return <NameProject idea={idea} />;
  if (editing) return <EditIdea idea={idea} onDone={onDone} />;
  return (
    <Sheet title="Idée" hideTitle>
      {/* Une idée peut faire un paragraphe : du texte, pas un titre. */}
      <p className="text-lg leading-7 font-medium [overflow-wrap:anywhere]">{idea.text}</p>
      <Button
        className="mt-6 w-full"
        onClick={() => {
          setNaming(true);
        }}
      >
        En faire un projet
      </Button>
      <div className="mt-2.5 grid grid-cols-2 gap-2.5">
        <Button
          variant="secondary"
          disabled={archive.isPending}
          onClick={() => {
            archive.mutate();
          }}
        >
          Archiver
        </Button>
        <Button
          variant="secondary"
          onClick={() => {
            setEditing(true);
          }}
        >
          Modifier
        </Button>
      </div>
      <Button
        variant="danger-quiet"
        className="mt-2.5 w-full"
        onClick={() => {
          setRemoving(true);
        }}
      >
        Supprimer
      </Button>
      <Alert error={archive.error} />
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title="Supprimer cette idée ?"
        description="Elle disparaît pour de bon. Pour la garder sans l'avoir sous les yeux, archive-la."
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await removeIdea(idea.id);
          onDone();
          void refresh();
        }}
      />
    </Sheet>
  );
}

/** Corriger une idée : le même champ que pour la noter, dictée comprise. */
function EditIdea({ idea, onDone }: { idea: Idea; onDone: () => void }) {
  const refresh = useRefresh();
  const [text, setText] = useState(idea.text);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => updateIdea(idea.id, text.trim()),
    onSuccess: async () => {
      onDone();
      await refresh();
    },
    onError: (failure) => {
      setError(failureText(failure));
    },
  });
  return (
    <Sheet title="Modifier l'idée" hideTitle>
      <SpokenForm
        label="Ton idée"
        max={MAX_IDEA}
        text={text}
        onText={(words) => {
          setText(words);
          setError(null);
        }}
        error={error}
        onError={setError}
        busy={save.isPending}
        action="Enregistrer"
        onSubmit={() => {
          save.mutate();
        }}
      />
    </Sheet>
  );
}

/** L'idée courte est déjà un nom ; longue, elle devient la description et le nom reste à trouver. */
function NameProject({ idea }: { idea: Idea }) {
  const refresh = useRefresh();
  const navigate = useNavigate();
  const id = useId();
  const [name, setName] = useState(idea.text.length <= MAX_NAME ? idea.text : "");
  const create = useMutation({
    // Pas de description envoyée : le serveur reprend le texte de l'idée.
    mutationFn: () => addProject({ name, description: null, idea_id: idea.id }),
    onSuccess: async (project) => {
      await refresh();
      await navigate({ to: "/projets/$projectId", params: { projectId: project.id } });
    },
  });
  return (
    <Sheet title="En faire un projet" description="L'idée devient sa description.">
      <form
        aria-label="En faire un projet"
        className="mt-5 flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          create.mutate();
        }}
      >
        <label htmlFor={id} className="text-sm text-ink-muted">
          Nom du projet
        </label>
        <Input
          id={id}
          value={name}
          maxLength={MAX_NAME}
          required
          autoFocus
          autoComplete="off"
          onChange={(e) => {
            setName(e.target.value);
          }}
        />
        <Alert error={create.error} />
        <Button type="submit" className="mt-3 w-full" disabled={create.isPending || !name.trim()}>
          Créer le projet
        </Button>
      </form>
    </Sheet>
  );
}
