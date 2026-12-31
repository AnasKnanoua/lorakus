import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Plus } from "lucide-react";
import { useId, useState } from "react";

import { AcademicRefusedError, addCourse, type Course } from "@/api/academic";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { RowButton } from "@/components/ui/list";
import { Sheet } from "@/components/ui/sheet";
import { coursesQuery } from "@/lib/queries";

/** « Quel cours ? » : aucun, ou la liste, le choisi coché, et un nouveau cours sans quitter la feuille. */
export function CourseSheet({
  open,
  value,
  onOpenChange,
  onPick,
}: {
  open: boolean;
  value: string | null;
  onOpenChange: (open: boolean) => void;
  onPick: (id: string | null) => void;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Courses value={value} onPick={onPick} />
    </Dialog.Root>
  );
}

function Courses({ value, onPick }: { value: string | null; onPick: (id: string | null) => void }) {
  const courses = useQuery(coursesQuery);
  const [asked, setAsked] = useState(false);
  if (asked || courses.data?.length === 0) {
    return (
      <Sheet title="Nouveau cours">
        <div className="mt-4">
          <CourseForm
            focus
            onAdded={(course) => {
              setAsked(false);
              onPick(course.id);
            }}
          />
        </div>
      </Sheet>
    );
  }
  return (
    <Sheet title="Quel cours ?">
      {courses.isError && (
        <p role="alert" className="mt-3 text-sm text-danger">
          Tes cours n'ont pas pu être lus. Vérifie ta connexion.
        </p>
      )}
      <ul aria-label="Cours" className="-mx-4 mt-2">
        {courses.data && [{ id: null, name: "Sans cours" }, ...courses.data].map(({ id, name }) => (
          <li key={id} className="relative before:absolute before:inset-x-0 before:left-4 before:top-0 before:h-px before:bg-line first:before:hidden">
            <button
              type="button"
              aria-pressed={id === value}
              className="flex min-h-14 w-full items-center gap-3 px-4 py-2 text-left font-medium transition-colors hover:bg-hover focus-visible:-outline-offset-3"
              onClick={() => {
                onPick(id);
              }}
            >
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{name}</span>
              {id === value && <Check aria-hidden="true" className="size-6 shrink-0 text-accent" />}
            </button>
          </li>
        ))}
        <RowButton
          onClick={() => {
            setAsked(true);
          }}
        >
          <Plus aria-hidden="true" />
          Nouveau cours
        </RowButton>
      </ul>
    </Sheet>
  );
}

export function CourseForm({ focus = false, onAdded }: { focus?: boolean; onAdded?: (course: Course) => void }) {
  const queryClient = useQueryClient();
  const id = useId();
  const [name, setName] = useState("");
  const add = useMutation({
    mutationFn: () => addCourse(name),
    onSuccess: async (course) => {
      // Tout de suite dans la liste : qui l'attend peut le choisir.
      queryClient.setQueryData(coursesQuery.queryKey, (now) => now && [...now, course]);
      onAdded?.(course);
      await queryClient.invalidateQueries({ queryKey: ["academic"] });
    },
  });
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        event.stopPropagation(); // la feuille d'où l'on vient a peut-être son propre formulaire
        add.mutate();
      }}
      className="flex flex-col gap-2"
    >
      <label htmlFor={id} className="text-sm text-ink-muted">
        Nom du cours
      </label>
      <Input
        id={id}
        value={name}
        maxLength={80}
        required
        autoFocus={focus}
        autoComplete="off"
        placeholder="Statistiques"
        onChange={(e) => {
          setName(e.target.value);
        }}
      />
      {add.isError && (
        <p role="alert" className="text-sm text-danger">
          {add.error instanceof AcademicRefusedError ? add.error.message : "Ça n'a pas marché. Réessaie."}
        </p>
      )}
      <Button type="submit" className="mt-2 w-full" disabled={add.isPending || !name.trim()}>
        Ajouter
      </Button>
    </form>
  );
}
