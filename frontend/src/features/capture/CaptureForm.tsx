import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Folder, GraduationCap, Lightbulb, type LucideIcon } from "lucide-react";
import { useId, useState, type KeyboardEvent } from "react";

import { AcademicRefusedError, addAssessment } from "@/api/academic";
import { CaptureRefusedError, captureText } from "@/api/capture";
import { ApiError, ModuleDisabledError } from "@/api/client";
import { ProjectsRefusedError, addProject } from "@/api/projects";
import { Button, buttonVariants } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Input } from "@/components/ui/input";
import { KindChoice } from "@/features/academic/AssessmentSheet";
import { DictationButton } from "@/features/speech/DictationButton";
import { useDictation } from "@/features/speech/useDictation";
import { cn } from "@/lib/cn";
import { coursesQuery, todayQuery } from "@/lib/queries";

import { dueChoices } from "./due";

export type Kind = "idea" | "homework" | "project";

/** Ce qui est écrit reste écrit quand la feuille se ferme : rien n'est perdu. */
export interface Draft {
  kind: Kind;
  text: string;
  /** AAAA-MM-JJ ; vide : pas encore choisi. */
  due: string;
  course: string | null;
  /** Un examen plutôt qu'un devoir ; demandé seulement dans Cours. */
  exam: boolean;
  /** Un projet, en une phrase ; facultatif. */
  about: string;
}

export const EMPTY: Draft = { kind: "idea", text: "", due: "", course: null, exam: false, about: "" };

/** `max` : les limites du serveur. */
const KINDS: Record<Kind, { label: string; icon: LucideIcon; ask: string; max: number; done: string; again: string[] }> = {
  idea: {
    label: "Idée",
    icon: Lightbulb,
    ask: "Quelle idée ?",
    max: 4096,
    done: "Idée notée",
    again: ["projects"],
  },
  homework: {
    label: "Devoir",
    icon: GraduationCap,
    ask: "Quel devoir ?",
    max: 110,
    done: "Devoir noté",
    again: ["academic", "planning"],
  },
  project: { label: "Projet", icon: Folder, ask: "Quel projet ?", max: 80, done: "Projet créé", again: ["projects"] },
};

export const TITLES: Record<Kind, string> = {
  idea: "Noter une idée",
  homework: "Noter un devoir",
  project: "Noter un projet",
};

function refusal(error: unknown): string {
  if (
    error instanceof CaptureRefusedError ||
    error instanceof AcademicRefusedError ||
    error instanceof ProjectsRefusedError
  ) {
    return error.message;
  }
  // Seul un module désactivé rend 404 ici.
  if (error instanceof ApiError && error.status === 404) return "Active d'abord ce module depuis Mes choses.";
  return "Ça n'a pas été noté. Réessaie.";
}

/**
 * Une phrase, puis « Noter ». Un devoir demande en plus sa date et son cours, en un appui chacun ;
 * sa durée se dit plus tard, le serveur en suppose une. `fixed` : la page dit déjà quoi noter.
 */
export function CaptureForm({
  draft,
  onChange,
  fixed,
  onDone,
}: {
  draft: Draft;
  onChange: (next: Partial<Draft>) => void;
  fixed: boolean;
  onDone: (said: string) => void;
}) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();
  const { kind, text, due, course, exam, about } = draft;
  const ask = kind === "homework" && exam ? "Quel examen ?" : KINDS[kind].ask;
  const ready = text.trim() !== "" && (kind !== "homework" || (due !== "" && course !== null));

  const dictation = useDictation({
    onText: (heard) => {
      onChange({ text: text.trim() === "" ? heard : `${text.trimEnd()} ${heard}` });
    },
    onError: setError,
  });
  // Comme dans une conversation : le micro tant que rien n'est écrit, puis « Noter » à sa place.
  const talking = dictation.available && (text.trim() === "" || dictation.active);

  async function submit() {
    if (busy || !ready) return;
    setBusy(true);
    setError(null);
    try {
      if (kind === "idea") await captureText(text);
      else if (kind === "project") await addProject({ name: text.trim(), description: about.trim() || null });
      else if (course !== null) {
        const homework = { title: text.trim(), due_on: due, weight: null, estimate_minutes: null };
        await addAssessment(course, { kind: exam ? "exam" : "assignment", ...homework });
      }
      onDone(kind === "homework" && exam ? "Examen noté" : KINDS[kind].done);
      await Promise.all(KINDS[kind].again.map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    } catch (failure) {
      setError(refusal(failure));
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Une phrase tient sur une ligne : Entrée note, même au clavier du téléphone.
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <form
      className="mt-1 flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <textarea
        autoFocus
        rows={2}
        maxLength={KINDS[kind].max}
        enterKeyHint="done"
        aria-label={ask}
        placeholder={ask}
        value={text}
        aria-invalid={error !== null}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => {
          onChange({ text: event.target.value });
        }}
        onKeyDown={onKeyDown}
        className="w-full resize-none rounded-field bg-soft px-4 py-3 text-lg leading-7 text-ink outline-none placeholder:text-ink-muted focus:shadow-[inset_0_0_0_2px_var(--accent)]"
      />
      {!fixed && (
        <div role="group" aria-label="Quoi noter" className="grid grid-cols-3 gap-2">
          {(Object.keys(KINDS) as Kind[]).map((key) => {
            const { label, icon: Icon } = KINDS[key];
            return (
              <Chip
                key={key}
                pressed={key === kind}
                className="rounded-[0.875rem] px-1"
                onPress={() => {
                  setError(null);
                  onChange({ kind: key });
                }}
              >
                <Icon aria-hidden="true" />
                {label}
              </Chip>
            );
          })}
        </div>
      )}
      {kind === "homework" && fixed && (
        <KindChoice
          kind={exam ? "exam" : "assignment"}
          onChange={(next) => {
            onChange({ exam: next === "exam" });
          }}
        />
      )}
      {kind === "project" && (
        <Input
          aria-label="En une phrase, facultatif"
          placeholder="En une phrase (facultatif)"
          maxLength={500}
          autoComplete="off"
          value={about}
          onChange={(event) => {
            onChange({ about: event.target.value });
          }}
        />
      )}
      {kind === "homework" && <HomeworkDetails due={due} course={course} onChange={onChange} />}
      {error && (
        <p id={errorId} role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex min-h-14 items-center justify-end gap-2">
        <DictationButton dictation={dictation} main={talking} disabled={busy} className="size-14" />
        {!talking && (
          <Button type="submit" className="min-w-38" disabled={busy || !ready}>
            Noter
          </Button>
        )}
      </div>
    </form>
  );
}

function HomeworkDetails({
  due,
  course,
  onChange,
}: {
  due: string;
  course: string | null;
  onChange: (next: Partial<Draft>) => void;
}) {
  const courses = useQuery(coursesQuery);
  // Le jour vient du serveur (fuseau du compte) ; sans lui, la date se choisit au calendrier.
  const today = useQuery(todayQuery).data?.day;
  const choices = today ? dueChoices(today) : [];
  const [other, setOther] = useState(due !== "" && !choices.some((c) => c.iso === due));

  if (courses.error instanceof ModuleDisabledError || courses.data?.length === 0) {
    return (
      <div className="flex items-center justify-between gap-3">
        <p className="text-ink-muted">Un devoir va avec un cours. Ajoutes-en un d'abord.</p>
        <Link to="/academic" className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "shrink-0")}>
          Cours
        </Link>
      </div>
    );
  }
  return (
    <>
      <div role="group" aria-label="Pour quand" className="flex flex-wrap gap-2">
        {choices.map(({ iso, label }) => (
          <Chip
            key={iso}
            pressed={!other && iso === due}
            onPress={() => {
              setOther(false);
              onChange({ due: iso });
            }}
          >
            {label}
          </Chip>
        ))}
        <Chip
          pressed={other}
          onPress={() => {
            setOther(true);
            onChange({ due: "" });
          }}
        >
          Autre date
        </Chip>
        {other && (
          <Input
            type="date"
            aria-label="Date du devoir"
            min={today}
            value={due}
            onChange={(event) => {
              onChange({ due: event.target.value });
            }}
          />
        )}
      </div>
      <div role="group" aria-label="Cours" className="flex flex-wrap gap-2">
        {courses.data?.map(({ id, name }) => (
          <Chip
            key={id}
            pressed={id === course}
            onPress={() => {
              onChange({ course: id });
            }}
          >
            {name}
          </Chip>
        ))}
        {courses.isError && (
          <p role="alert" className="text-sm text-danger">
            Tes cours n'ont pas pu être lus. Vérifie ta connexion.
          </p>
        )}
      </div>
    </>
  );
}
