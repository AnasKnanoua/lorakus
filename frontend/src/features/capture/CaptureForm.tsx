import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { AcademicRefusedError, addAssessment } from "@/api/academic";
import { CaptureRefusedError, captureText } from "@/api/capture";
import { ApiError, ModuleDisabledError } from "@/api/client";
import { ProjectsRefusedError, addProject } from "@/api/projects";
import { DateSheet } from "@/components/DateSheet";
import { buttonVariants } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Choice, Choices } from "@/components/ui/choice";
import { Input } from "@/components/ui/input";
import { CourseSheet } from "@/features/academic/CourseSheet";
import { SpokenForm } from "@/features/speech/SpokenForm";
import { cn } from "@/lib/cn";
import { longDate } from "@/lib/format";
import { coursesQuery, todayQuery } from "@/lib/queries";

import { readPhrase } from "./phrase";

export type Kind = "idea" | "homework" | "exam" | "project";
type Asked = "due" | "course";

/** Ce qui est écrit reste écrit quand la feuille se ferme : rien n'est perdu. */
export interface Draft {
  kind: Kind;
  text: string;
  /** Choisi au calendrier (AAAA-MM-JJ) : passe avant ce que dit la phrase. Vide : la phrase décide. */
  due: string;
  /** Choisi dans la liste, de même ; `NO_COURSE` : sans cours, même si la phrase en nomme un. */
  course: string | null;
  /** Un projet, en une phrase ; facultatif. */
  about: string;
}

const NO_COURSE = "";

export const EMPTY: Draft = { kind: "idea", text: "", due: "", course: null, about: "" };

/** `max` : les limites du serveur. `hint` : un exemple, quand la phrase dit plus qu'un nom. */
const KINDS: Record<Kind, { label: string; ask: string; hint?: string; max: number; done: string; again: string[] }> = {
  idea: { label: "Idée", ask: "Quelle idée ?", max: 4096, done: "Idée notée", again: ["projects"] },
  homework: {
    label: "Devoir",
    ask: "Quel devoir ?",
    hint: "TP de réseaux pour vendredi",
    max: 110,
    done: "Devoir noté",
    again: ["academic", "planning"],
  },
  exam: {
    label: "Examen",
    ask: "Quel examen ?",
    hint: "Partiel de réseaux vendredi",
    max: 110,
    done: "Examen noté",
    again: ["academic", "planning"],
  },
  project: { label: "Projet", ask: "Quel projet ?", max: 80, done: "Projet créé", again: ["projects"] },
};

export const TITLES: Record<Kind, string> = {
  idea: "Noter une idée",
  homework: "Noter un devoir",
  exam: "Noter un examen",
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
 * Une phrase, puis « Noter ». D'un devoir ou d'un examen, la phrase dit aussi le jour et le cours
 * (phrase.ts) ; le jour, s'il manque, se demande au moment de noter. Sans cours, c'est noté sans
 * cours (D-AI). La durée se dit plus tard, le serveur en suppose une. `kinds` : ce que la page permet de noter.
 */
export function CaptureForm({
  draft,
  onChange,
  kinds,
  onDone,
}: {
  draft: Draft;
  onChange: (next: Partial<Draft>) => void;
  kinds: readonly Kind[];
  onDone: (said: string) => void;
}) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { kind, text, about } = draft;
  const { ask, hint, max, done, again } = KINDS[kind];

  const graded = kind === "homework" || kind === "exam";
  const courses = useQuery({ ...coursesQuery, enabled: graded }).data ?? [];
  // Le jour vient du serveur (fuseau du compte) ; sans lui, « vendredi » ne se lit pas.
  const today = useQuery({ ...todayQuery, enabled: graded }).data?.day;
  const reading = (words: string, known = courses) =>
    readPhrase(words, { today, courses: known, exam: kind === "exam", corrected: draft.due !== "" });
  const read = reading(text);
  const due = draft.due || (read.due ?? "");
  const course = draft.course ?? read.course;
  const [opened, setOpened] = useState<Asked | null>(null);

  /** Un jour ou un cours écrit après coup remplace celui qui avait été choisi. */
  function write(words: string) {
    const next = reading(words);
    onChange({
      text: words,
      ...(next.due !== null && next.due !== read.due && { due: "" }),
      ...(next.course !== null && next.course !== read.course && { course: null }),
    });
  }

  async function submit() {
    if (graded && due === "") {
      setOpened("due");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (kind === "idea") await captureText(text);
      else if (kind === "project") await addProject({ name: text.trim(), description: about.trim() || null });
      else {
        // Liste des cours pas encore lue : la lire d'abord, sinon le cours écrit serait perdu sans le dire.
        const said = reading(text, await queryClient.query({ ...coursesQuery, staleTime: "static" }));
        const homework = { title: said.title, due_on: due, weight: null, estimate_minutes: null };
        await addAssessment({ course_id: (draft.course ?? said.course) || null, kind: kind === "exam" ? "exam" : "assignment", ...homework });
      }
      onDone(done);
      await Promise.all(again.map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    } catch (failure) {
      setError(refusal(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <SpokenForm
      label={ask}
      hint={hint}
      max={max}
      text={text}
      onText={write}
      error={error}
      onError={setError}
      busy={busy}
      onSubmit={() => {
        void submit();
      }}
    >
      {kinds.length > 1 && (
        <div
          role="group"
          aria-label="Quoi noter"
          className={cn("grid gap-2", kinds.length > 2 ? "grid-cols-4" : "grid-cols-2")}
          // Le champ garde le focus : le clavier du téléphone ne se ferme pas pour se rouvrir.
          onMouseDown={(event) => {
            event.preventDefault();
          }}
        >
          {kinds.map((key) => (
            <Chip
              key={key}
              pressed={key === kind}
              className="rounded-[0.875rem] px-1"
              onPress={() => {
                setError(null);
                onChange({ kind: key });
              }}
            >
              {KINDS[key].label}
            </Chip>
          ))}
        </div>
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
      {graded && (
        <Understood
          due={due}
          course={course || null}
          opened={opened}
          onOpen={setOpened}
          onPick={(next) => {
            onChange(next);
            setOpened(null);
          }}
        />
      )}
    </SpokenForm>
  );
}

/** « Pour » et « Cours » : ce que la phrase dit, à corriger d'un appui. */
function Understood({
  due,
  course,
  opened,
  onOpen,
  onPick,
}: {
  due: string;
  course: string | null;
  opened: Asked | null;
  onOpen: (next: Asked | null) => void;
  onPick: (next: Partial<Draft>) => void;
}) {
  const courses = useQuery(coursesQuery);
  if (courses.error instanceof ModuleDisabledError) {
    return (
      <div className="flex items-center justify-between gap-3">
        <p className="text-ink-muted">Active d'abord les cours.</p>
        <Link to="/academic" className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "shrink-0")}>
          Cours
        </Link>
      </div>
    );
  }
  const toggle = (which: Asked) => (open: boolean) => {
    onOpen(open ? which : null);
  };
  return (
    <>
      <Choices>
        <Choice
          label="Pour"
          value={due === "" ? null : longDate(due)}
          onPress={() => {
            onOpen("due");
          }}
        />
        <Choice
          label="Cours"
          value={courses.data ? (courses.data.find(({ id }) => id === course)?.name ?? "Aucun") : "…"}
          onPress={() => {
            onOpen("course");
          }}
        />
      </Choices>
      <DateSheet
        open={opened === "due"}
        value={due === "" ? null : due}
        onOpenChange={toggle("due")}
        onPick={(iso) => {
          onPick({ due: iso });
        }}
      />
      <CourseSheet
        open={opened === "course"}
        value={course}
        onOpenChange={toggle("course")}
        onPick={(id) => {
          onPick({ course: id ?? NO_COURSE });
        }}
      />
    </>
  );
}
