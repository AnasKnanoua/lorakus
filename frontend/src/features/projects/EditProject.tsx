import * as Dialog from "@radix-ui/react-dialog";
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { updateProject, type Project } from "@/api/projects";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { TextArea } from "@/components/ui/textarea";
import { useRefreshTasks } from "@/lib/useFinished";

import { Alert } from "./shared";

/** Corriger un projet : son nom et sa description. Le nouveau nom passe aussi dans Ma journée. */
export function EditProject({
  project,
  open,
  onOpenChange,
}: {
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Sheet title="Modifier">
        <EditForm
          project={project}
          onDone={() => {
            onOpenChange(false);
          }}
        />
      </Sheet>
    </Dialog.Root>
  );
}

function EditForm({ project, onDone }: { project: Project; onDone: () => void }) {
  const refresh = useRefreshTasks();
  const form = useRef<HTMLFormElement>(null);
  const [name, setName] = useState(project.name);
  const [about, setAbout] = useState(project.description ?? "");
  const save = useMutation({
    mutationFn: () => updateProject(project.id, { name, description: about.trim() || null }),
    onSuccess: async () => {
      onDone();
      await refresh();
    },
  });
  return (
    <form
      ref={form}
      aria-label={`Modifier « ${project.name} »`}
      className="mt-4 flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!save.isPending) save.mutate();
      }}
    >
      <Field label="Nom">
        {(id) => (
          <Input
            id={id}
            value={name}
            maxLength={80}
            required
            autoComplete="off"
            enterKeyHint="next"
            onChange={(e) => {
              setName(e.target.value);
            }}
          />
        )}
      </Field>
      <Field label="Description, facultative">
        {(id) => (
          <TextArea
            id={id}
            value={about}
            maxLength={500}
            onEnter={() => form.current?.requestSubmit()}
            onChange={(e) => {
              setAbout(e.target.value);
            }}
          />
        )}
      </Field>
      <Alert error={save.error} />
      <Button type="submit" className="mt-1 w-full" disabled={save.isPending || !name.trim()}>
        Enregistrer
      </Button>
    </form>
  );
}
