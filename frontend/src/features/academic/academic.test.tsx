/**
 * Page « Cours » (PR 46, D-AC), contre le faux backend : activation, premier cours, noter un
 * examen, retards calculés par le serveur, correction, fin, suppression, navigation,
 * accessibilité.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it, vi } from "vitest";

import { emptyToday, installFakeApi, type FakeAssessment, type FakeCourse } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

import { duration, hoursToMinutes, longDate, minutesToHours, relativeDay, shortDay, weight } from "@/lib/format";
import { hues } from "@/lib/hues";

const ML: FakeCourse = { id: "c1", name: "Machine Learning" };
const ALGO: FakeCourse = { id: "c2", name: "Algo" };

function homework(overrides: Partial<FakeAssessment> = {}): FakeAssessment {
  return {
    id: "a1",
    course_id: "c1",
    kind: "assignment",
    title: "TP 2",
    due_on: "2026-11-20",
    weight: null,
    estimate_minutes: null,
    status: "open",
    completed_at: null,
    ...overrides,
  };
}

describe("format des évaluations", () => {
  it("écrit la date en entier, sans dépendre du fuseau de l'appareil", () => {
    const now = new Date(2026, 10, 18);
    expect(longDate("2026-11-20", now)).toBe("vendredi 20 novembre");
    expect(longDate("2026-11-01", now)).toBe("dimanche 1 novembre");
    expect(longDate("2027-01-04", now)).toBe("lundi 4 janvier 2027");
  });

  it("dit la position du jour, les durées et les coefficients en français", () => {
    expect([0, 1, 2, -1, -3].map(relativeDay)).toEqual([
      "aujourd'hui",
      "demain",
      "dans 2 jours",
      "hier",
      "il y a 3 jours",
    ]);
    expect([45, 60, 180, 90, 65].map(duration)).toEqual(["45 min", "1 h", "3 h", "1 h 30", "1 h 05"]);
    expect([2, 0.5, 1.25].map(weight)).toEqual(["2", "0,5", "1,25"]);
  });

  it("convertit les heures saisies en minutes, et inversement", () => {
    expect(["3", "1,5", "1.25", " 0,5 ", "0.01"].map(hoursToMinutes)).toEqual([180, 90, 75, 30, 1]);
    expect(["1h30", "1 h 30", "1\u00a0h\u00a030", "2 H", "1h05", "45 min", "90min"].map(hoursToMinutes)).toEqual([
      90, 90, 90, 120, 65, 45, 90,
    ]);
    // Ce que l'interface écrit elle-même se relit tel quel.
    for (const minutes of [45, 60, 90, 65, 605]) expect(hoursToMinutes(duration(minutes))).toBe(minutes);
    expect(["", "  "].map(hoursToMinutes)).toEqual([null, null]);
    // Refusé, et surtout pas « aucune durée ».
    for (const text of ["abc", "0", "-2", "1h75", "1,5 h 30", "deux heures", "200"]) {
      expect(hoursToMinutes(text)).toBeUndefined();
    }
    expect([null, 180, 90, 75].map(minutesToHours)).toEqual(["", "3", "1,5", "1,25"]);
  });
});

/** Le texte de chaque ligne, espaces réduits. */
const texts = (list: HTMLElement) =>
  within(list)
    .getAllByRole("listitem", { hidden: true })
    .map((li) => li.textContent.replace(/\s+/g, " ").trim());

describe("dates courtes et couleurs", () => {
  it("dit le jour de la semaine à moins de sept jours, la date sinon", () => {
    expect(shortDay("2026-11-17", -1)).toBe("hier");
    expect(shortDay("2026-11-18", 0)).toBe("aujourd'hui");
    expect(shortDay("2026-11-20", 2)).toBe("vendredi");
    expect(shortDay("2026-11-14", -4)).toBe("samedi");
    // Dans sept jours pile : « mercredi » se lirait comme aujourd'hui.
    expect(shortDay("2026-11-25", 7)).toBe("25 nov.");
    expect(shortDay("2026-11-20")).toBe("20 nov.");
  });

  it("donne cinq couleurs différentes, les mêmes quel que soit l'ordre", () => {
    const ids = ["c1", "c2", "c3", "c4", "c5"];
    const given = hues(ids);
    expect(new Set(given.values()).size).toBe(5);
    expect(hues([...ids].reverse())).toEqual(given);
    expect(hues([...ids, "c6"]).get("c6")).toBeDefined();
  });
});

describe("cours", () => {
  it("activé, il n'exige aucun cours ; le premier s'ajoute depuis la page", async () => {
    const state = installFakeApi({ loggedIn: true, academicEnabled: false });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Activer" }));
    expect(state.academicEnabled).toBe(true);

    expect(await screen.findByText("Rien à rendre pour l'instant.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Ajouter un cours" }));
    await user.type(await screen.findByLabelText("Nom du cours"), "Machine Learning");
    await user.click(screen.getByRole("button", { name: "Ajouter" }));

    await user.click(await screen.findByText("Mes cours"));
    expect(screen.getByRole("button", { name: "Supprimer le cours Machine Learning" })).toBeVisible();
    expect(state.courses.map((c) => c.name)).toEqual(["Machine Learning"]);
  });

  it("note un examen avec le bouton de la page", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML, ALGO], today: emptyToday() });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Devoir" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Noter un devoir" }));
    await user.click(within(sheet.getByRole("group", { name: "Quoi noter" })).getByRole("button", { name: "Examen" }));
    await user.type(sheet.getByLabelText("Quel examen ?"), "Partiel vendredi");
    expect(await sheet.findByRole("button", { name: /^Pour vendredi 20 novembre/ })).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Cours Aucun" }));
    await user.click(await screen.findByRole("button", { name: "Machine Learning" }));
    await user.click(sheet.getByRole("button", { name: "Noter" }));

    expect(await screen.findByText("Examen noté")).toBeVisible();
    expect(texts(await screen.findByRole("list", { name: "7 prochains jours" }))).toEqual([
      "Partiel Examen · Machine Learning vendredi",
    ]);
    expect(state.requests.find((r) => r.method === "POST" && r.path.endsWith("/assessments"))?.body).toEqual({
      course_id: "c1",
      kind: "exam",
      title: "Partiel",
      due_on: "2026-11-20",
      weight: null,
      estimate_minutes: null,
    });
  });

  it("sépare les retards, d'après le serveur, la semaine et la suite", async () => {
    installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [
        homework({ id: "a1", title: "Rapport", due_on: "2026-11-16" }),
        homework({ id: "a2", title: "Quiz", due_on: "2026-11-18" }),
        homework({ id: "a3", title: "TP 2", due_on: "2026-11-25", estimate_minutes: 180 }),
        homework({ id: "a4", title: "Partiel", kind: "exam", due_on: "2026-11-26" }),
      ],
    });
    renderApp("/academic");

    expect(texts(await screen.findByRole("list", { name: "En retard" }))).toEqual(["Rapport Machine Learning lundi"]);
    expect(screen.getByText("lundi")).toHaveClass("text-danger");
    expect(texts(screen.getByRole("list", { name: "7 prochains jours" }))).toEqual([
      "Quiz Machine Learning aujourd'hui", // à rendre aujourd'hui : pas encore en retard
      "TP 2 Machine Learning · 3 h 25 nov.",
    ]);
    expect(screen.getByText("aujourd'hui")).not.toHaveClass("text-danger");
    expect(texts(screen.getByRole("list", { name: "Plus tard" }))).toEqual(["Partiel Examen · Machine Learning 26 nov."]);
  });

  it("met la date d'un devoir noté sans, en deux appuis", async () => {
    const state = installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [
        homework({ id: "a1", title: "Rapport", due_on: "2026-11-16" }),
        homework({ id: "a2", title: "TP 2", due_on: "2026-11-20" }),
        homework({ id: "a3", title: "Devoir 1", due_on: null, estimate_minutes: 90, weight: 2 }),
      ],
      today: emptyToday(),
    });
    renderApp("/academic");
    const user = userEvent.setup();

    const waiting = await screen.findByRole("list", { name: "Date à préciser" });
    expect(texts(waiting)).toEqual(["Devoir 1 Machine Learning · 1 h 30 choisir"]);
    expect(screen.getAllByRole("list").map((l) => l.getAttribute("aria-label")).slice(0, 3)).toEqual([
      "En retard",
      "Date à préciser",
      "7 prochains jours",
    ]);

    await user.click(within(waiting).getByRole("button", { name: /^Devoir 1/ }));
    const days = within(await screen.findByRole("dialog", { name: "Pour quand ?" }));
    expect(days.getByText("Devoir 1 · Machine Learning")).toBeVisible();
    await user.click(await days.findByRole("button", { name: /^lundi 23 novembre/ }));

    await waitFor(() => {
      expect(screen.queryByRole("list", { name: "Date à préciser" })).toBeNull();
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    // Rien d'autre ne change : ni son cours, ni sa durée, ni son coefficient.
    expect(state.requests.filter((r) => r.method === "PUT").map((r) => r.body)).toEqual([
      { course_id: "c1", kind: "assignment", title: "Devoir 1", due_on: "2026-11-23", weight: 2, estimate_minutes: 90 },
    ]);
  });

  it("sans date : dit pourquoi elle est refusée, et laisse le reste à portée", async () => {
    installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [
        homework({ id: "a1", title: "DM", due_on: "2026-11-19" }),
        homework({ id: "a2", title: "DM", due_on: null }),
      ],
      today: emptyToday(),
    });
    renderApp("/academic");
    const user = userEvent.setup();
    const waiting = await screen.findByRole("list", { name: "Date à préciser" });
    await user.click(within(waiting).getByRole("button", { name: /^DM/ }));
    const sheet = within(await screen.findByRole("dialog", { name: "Pour quand ?" }));
    await user.click(sheet.getByRole("button", { name: "Demain" }));
    expect(await sheet.findByRole("alert")).toHaveTextContent("existe déjà");

    await user.click(sheet.getByRole("button", { name: "Autre chose" }));
    const about = within(await screen.findByRole("dialog", { name: "DM" }));
    expect(about.getByText("Date à préciser.")).toBeVisible();
    expect(about.getByRole("button", { name: "Supprimer" })).toBeVisible();
  });

  it("« Modifier » enlève une date, et garde l'absence de date", async () => {
    const state = installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [homework({ id: "a1", title: "TP 2", due_on: "2026-11-20" })],
      today: emptyToday(),
    });
    renderApp("/academic");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^TP 2/ }));
    await user.click(await screen.findByRole("button", { name: "Modifier" }));
    await user.click(await screen.findByRole("button", { name: /^Pour vendredi 20 novembre/ }));
    await user.click(await screen.findByRole("button", { name: "Sans date" }));
    expect(await screen.findByRole("button", { name: "Pour Choisir" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("list", { name: "Date à préciser" })).toBeVisible();
    expect(state.assessments[0]?.due_on).toBeNull();
  });

  it("ne termine une évaluation qu'après la question", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [homework()] });
    renderApp("/academic");
    const user = userEvent.setup();

    // Toucher le rond « pour voir » ne termine rien : une feuille demande, et la fermer suffit.
    await user.click(await screen.findByRole("button", { name: "Terminer TP 2" }));
    const asked = await screen.findByRole("dialog", { name: "Terminer « TP 2 » ?" });
    expect(asked).toHaveTextContent("Ça t'a pris combien de temps ?");
    await user.click(within(asked).getByRole("button", { name: "Fermer" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(state.requests.some((r) => r.path.endsWith("/complete"))).toBe(false);

    await user.click(screen.getByRole("button", { name: "Terminer TP 2" }));
    await user.click(await screen.findByRole("button", { name: "Terminer" }));

    expect(await screen.findByText("Rien à rendre pour l'instant.")).toBeVisible();
    expect(state.assessments[0]?.status).toBe("done");
    expect(state.requests.find((r) => r.path.endsWith("/complete"))?.body).toBeNull(); // aucun temps inventé
    await user.click(await screen.findByText("Terminés"));
    expect(texts(screen.getByRole("list", { name: "Terminés" }))).toEqual([
      "TP 2 Machine Learning · terminé le 18 nov.",
    ]);
  });

  it("note le temps passé quand on le donne", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [homework()] });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^TP 2 Machine/ }));
    await user.click(await screen.findByRole("button", { name: "J'ai fini" }));
    await user.click(await screen.findByRole("button", { name: "3 h" }));
    await user.click(screen.getByRole("button", { name: "Terminer" }));
    await waitFor(() => {
      expect(state.assessments[0]?.status).toBe("done");
    });
    expect(state.requests.find((r) => r.path.endsWith("/complete"))?.body).toEqual({ actual_minutes: 180 });
  });

  it("dit que terminer a échoué, sans fermer la feuille", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [homework()] });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Terminer TP 2" }));
    const dialog = await screen.findByRole("dialog", { name: "Terminer « TP 2 » ?" });
    // Terminée entre-temps ailleurs (chat) : le serveur refuse la seconde fin.
    const [row] = state.assessments;
    if (row) row.status = "done";
    await user.click(within(dialog).getByRole("button", { name: "Terminer" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Cette évaluation est déjà terminée.");
  });

  it("« Annuler » remet un devoir à faire", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [homework()] });
    renderApp("/academic");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Terminer TP 2" }));
    await user.click(await screen.findByRole("button", { name: "Terminer" }));
    await screen.findByText("Rien à rendre pour l'instant.");
    await user.click(screen.getByRole("button", { name: "Annuler" }));
    expect(await screen.findByRole("button", { name: "Terminer TP 2" })).toBeVisible();
    expect(state.assessments[0]).toMatchObject({ status: "open", completed_at: null });
  });

  it("rouvre un devoir terminé ; refusé, il dit pourquoi", async () => {
    const DONE = homework({ status: "done", completed_at: "2026-11-15T12:00:00Z" });
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [DONE, homework({ id: "a2" })] });
    renderApp("/academic");
    const user = userEvent.setup();
    await user.click(await screen.findByText("Terminés"));
    await user.click(within(screen.getByRole("list", { name: "Terminés" })).getByRole("button", { name: /^TP 2/ }));
    const sheet = within(await screen.findByRole("dialog", { name: "TP 2" }));
    expect(sheet.getByText("Machine Learning. Terminé dimanche 15 novembre.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Remettre à faire" }));
    // Le même a été recréé entre-temps.
    expect(await sheet.findByRole("alert")).toHaveTextContent("Cette évaluation existe déjà, avec la même échéance.");
    expect(DONE.status).toBe("done");

    state.assessments = [DONE];
    await user.click(sheet.getByRole("button", { name: "Remettre à faire" }));
    expect(await screen.findByRole("button", { name: "Terminer TP 2" })).toBeVisible();
    expect(screen.getByText("C'est de nouveau à faire.")).toBeVisible();
    expect(screen.queryByText("Terminés")).toBeNull();
  });

  it("dit tout ce qu'on sait d'un examen, puis le corrige", async () => {
    const state = installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [homework({ kind: "exam", estimate_minutes: 90, weight: 0.5 })],
    });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^TP 2 Examen/ }));
    const about = within(await screen.findByRole("dialog", { name: "TP 2" }));
    expect(about.getByText("Examen · Machine Learning · 1 h 30 · coefficient 0,5")).toBeVisible();
    expect(about.getByText("Pour vendredi 20 novembre (dans 2 jours).")).toBeVisible();
    await user.click(about.getByRole("button", { name: "Modifier" }));

    const form = within(await screen.findByRole("form", { name: "Modifier « TP 2 »" }));
    expect(form.getByLabelText("Titre")).toHaveValue("TP 2");
    expect(form.getByLabelText("Révisions, en heures")).toHaveValue("1,5");
    expect(form.getByRole("button", { name: "Examen" })).toHaveAttribute("aria-pressed", "true");
    await user.click(form.getByRole("button", { name: "Devoir" }));
    await user.click(form.getByRole("button", { name: /^Pour vendredi 20 novembre/ }));
    await user.click(await screen.findByRole("button", { name: /^vendredi 27 novembre/ }));
    expect(await form.findByRole("button", { name: /^Pour vendredi 27 novembre/ })).toBeVisible();
    await user.clear(form.getByLabelText("Durée, en heures"));
    // Un coefficient impossible est refusé avant d'envoyer.
    await user.clear(form.getByLabelText("Coefficient"));
    await user.type(form.getByLabelText("Coefficient"), "150");
    await user.click(form.getByRole("button", { name: "Enregistrer" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Le coefficient doit être plus grand que 0");
    expect(state.requests.some((r) => r.method === "PUT")).toBe(false);
    await user.clear(form.getByLabelText("Coefficient"));
    await user.type(form.getByLabelText("Coefficient"), "2,5");
    await user.click(form.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(texts(await screen.findByRole("list", { name: "Plus tard" }))).toEqual(["TP 2 Machine Learning 27 nov."]);
    expect(state.requests.find((r) => r.method === "PUT")?.body).toEqual({
      course_id: "c1", // toujours envoyé : absent, le serveur n'y toucherait pas
      kind: "assignment",
      title: "TP 2",
      due_on: "2026-11-27",
      weight: 2.5,
      estimate_minutes: null,
    });
  });

  describe("révisions d'un examen", () => {
    const EXAM = homework({
      kind: "exam",
      title: "Partiel",
      due_on: "2026-11-27",
      estimate_minutes: 240,
      sessions: { total: 4, done: 1, next_id: "s2", next_on: "2026-11-20", removable: true, can_plan: false, follows: true },
    });

    it("dit où il en est, sur la ligne et dans la feuille", async () => {
      installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...EXAM }] });
      renderApp("/academic");
      const later = await screen.findByRole("list", { name: "Plus tard" });
      expect(texts(later)).toEqual(["Partiel Révisé 1 sur 4 · Machine Learning 27 nov."]);
      await userEvent.click(within(later).getByRole("button", { name: /^Partiel/ }));
      const sheet = await screen.findByRole("dialog");
      expect(within(sheet).getByText("Révisé 1 fois sur 4, la suite dans 2 jours.")).toBeVisible();
      expect(within(sheet).queryByText(/4 h/)).toBeNull(); // les séances le disent déjà
    });

    it("termine une séance, pas l'examen, et se rattrape", async () => {
      const state = installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...EXAM }] });
      renderApp("/academic");
      await userEvent.click(await screen.findByRole("button", { name: /^Partiel/ }));
      await userEvent.click(await screen.findByRole("button", { name: "J'ai fait une séance" }));
      expect(await screen.findByRole("dialog", { name: "Terminer « Réviser Partiel » ?" })).toBeVisible();
      await userEvent.click(screen.getByRole("button", { name: "Terminer" }));
      expect(await screen.findByText(/Révisé 2 sur 4/)).toBeVisible();
      expect(state.assessments[0]?.status).toBe("open");
      await userEvent.click(screen.getByRole("button", { name: "Annuler" }));
      expect(await screen.findByText(/Révisé 1 sur 4/)).toBeVisible();
    });

    it("le rond termine l'examen, et prévient pour les séances qui restent", async () => {
      const state = installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...EXAM }] });
      renderApp("/academic");
      await userEvent.click(await screen.findByRole("button", { name: "Terminer Partiel" }));
      expect(await screen.findByText(/Les 3 étapes qui restent aussi/)).toBeVisible();
      await userEvent.click(screen.getByRole("button", { name: "Terminer" }));
      await waitFor(() => {
        expect(state.assessments[0]?.status).toBe("done");
      });
    });

    it("ne promet pas de suivre la durée quand il en a retiré une", async () => {
      const fixed = { ...EXAM, sessions: EXAM.sessions ? { ...EXAM.sessions, follows: false } : null };
      for (const [exam, label] of [
        [EXAM, "Révisions, en heures"],
        [fixed, "Durée, en heures"],
      ] as const) {
        installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...exam }] });
        const shown = renderApp("/academic");
        await userEvent.click(await screen.findByRole("button", { name: /^Partiel/ }));
        await userEvent.click(await screen.findByRole("button", { name: "Modifier" }));
        expect(await screen.findByLabelText(label)).toBeVisible();
        shown.unmount();
      }
    });

    it("fermée pendant le retrait, la feuille ne se rouvre pas", async () => {
      const state = installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...EXAM }] });
      const answer = vi.mocked(fetch).getMockImplementation();
      if (!answer) throw new Error("faux backend absent");
      let release = () => {};
      const held = new Promise<void>((resolve) => {
        release = resolve;
      });
      vi.mocked(fetch).mockImplementation(async (input, init) => {
        const response = await answer(input, init);
        if ((input instanceof Request ? input.url : String(input)).endsWith("/sessions")) await held;
        return response;
      });
      renderApp("/academic");
      await userEvent.click(await screen.findByRole("button", { name: /^Partiel/ }));
      await userEvent.click(await screen.findByRole("button", { name: "Retirer les révisions" }));
      await userEvent.keyboard("{Escape}");
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      release();
      await waitFor(() => {
        expect(screen.queryByText(/Révisé 1 sur 4/)).toBeNull(); // la liste, elle, suit
      });
      expect(state.assessments[0]?.sessions?.can_plan).toBe(true);
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("se retirent d'un geste et se remettent, sans quitter la feuille", async () => {
      const state = installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...EXAM }] });
      renderApp("/academic");
      await userEvent.click(await screen.findByRole("button", { name: /^Partiel/ }));
      await userEvent.click(await screen.findByRole("button", { name: "Retirer les révisions" }));
      expect(await screen.findByText("Révisé 1 fois.")).toBeVisible();
      await userEvent.click(screen.getByRole("button", { name: "Remettre les révisions" }));
      expect(await screen.findByRole("button", { name: "Retirer les révisions" })).toBeVisible();
      expect(state.assessments[0]?.sessions?.total).toBe(4);
    });

    it("le jour de l'examen, « J'ai fini » le termine", async () => {
      installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [{ ...EXAM, due_on: "2026-11-18" }] });
      renderApp("/academic");
      await userEvent.click(await screen.findByRole("button", { name: /^Partiel/ }));
      await userEvent.click(await screen.findByRole("button", { name: "J'ai fini" }));
      expect(await screen.findByRole("dialog", { name: "Terminer « Partiel » ?" })).toBeVisible();
    });

    it("un devoir n'en parle pas", async () => {
      installFakeApi({ loggedIn: true, academicEnabled: true, courses: [ML], assessments: [homework({ sessions: null })] });
      renderApp("/academic");
      await userEvent.click(await screen.findByRole("button", { name: /^TP 2/ }));
      const sheet = await screen.findByRole("dialog");
      expect(within(sheet).queryByText(/[Rr]évision/)).toBeNull();
    });
  });

  it("montre un devoir sans cours parmi les autres, le termine et le retrouve", async () => {
    const state = installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [homework(), homework({ id: "a2", course_id: null, title: "DM", due_on: "2026-11-21" })],
    });
    renderApp("/academic");
    const user = userEvent.setup();
    expect(texts(await screen.findByRole("list", { name: "7 prochains jours" }))).toEqual([
      "TP 2 Machine Learning vendredi",
      "DM samedi",
    ]);
    await user.click(screen.getByRole("button", { name: "DM samedi" }));
    const about = await screen.findByRole("dialog", { name: "DM" });
    expect(about).not.toHaveTextContent(/null|undefined|cours/i);
    expect(within(about).getByText("Pour samedi 21 novembre (dans 3 jours).")).toBeVisible();
    await user.click(within(about).getByRole("button", { name: "J'ai fini" }));
    await user.click(await screen.findByRole("button", { name: "Terminer" }));

    await user.click(await screen.findByText("Terminés"));
    const done = screen.getByRole("list", { name: "Terminés" });
    expect(texts(done)).toEqual(["DM terminé le 18 nov."]);
    await user.click(within(done).getByRole("button", { name: /^DM/ }));
    const sheet = within(await screen.findByRole("dialog", { name: "DM" }));
    expect(sheet.getByText("Terminé mercredi 18 novembre.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Remettre à faire" }));
    expect(await screen.findByRole("button", { name: "Terminer DM" })).toBeVisible();
    expect(state.assessments[1]).toMatchObject({ status: "open", course_id: null });
  });

  it("montre un devoir sans cours même quand il n'y a aucun cours", async () => {
    installFakeApi({ loggedIn: true, courses: [], assessments: [homework({ course_id: null })] });
    renderApp("/academic");
    expect(await screen.findByRole("button", { name: "Terminer TP 2" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Ajouter un cours" })).toBeVisible();
  });

  it("donne un cours à un devoir, en change, puis le retire", async () => {
    const state = installFakeApi({
      loggedIn: true,
      courses: [ML, ALGO],
      assessments: [homework({ course_id: null })],
    });
    renderApp("/academic");
    const user = userEvent.setup();
    for (const [row, before, picked, after] of [
      ["TP 2 vendredi", "Cours Aucun", "Algo", "c2"],
      ["TP 2 Algo vendredi", "Cours Algo", "Machine Learning", "c1"],
      ["TP 2 Machine Learning vendredi", "Cours Machine Learning", "Sans cours", null],
    ] as const) {
      await user.click(await screen.findByRole("button", { name: row }));
      await user.click(await screen.findByRole("button", { name: "Modifier" }));
      const form = within(await screen.findByRole("form", { name: "Modifier « TP 2 »" }));
      await user.click(form.getByRole("button", { name: before }));
      const list = within(await screen.findByRole("dialog", { name: "Quel cours ?" }));
      const now = list.getAllByRole("button", { pressed: true }).map((b) => b.textContent);
      expect(now).toEqual([before === "Cours Aucun" ? "Sans cours" : before.replace("Cours ", "")]);
      await user.click(list.getByRole("button", { name: picked }));
      await user.click(await form.findByRole("button", { name: "Enregistrer" }));
      await waitFor(() => {
        expect(state.assessments[0]?.course_id).toBe(after);
      });
    }
    expect(await screen.findByRole("button", { name: "TP 2 vendredi" })).toBeVisible();
  });

  it("comprend « 1 h 30 » dans « Modifier », et refuse une durée illisible sans rien enregistrer", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [homework({ estimate_minutes: 60 })] });
    renderApp("/academic");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^TP 2 Machine/ }));
    await user.click(within(await screen.findByRole("dialog", { name: "TP 2" })).getByRole("button", { name: "Modifier" }));
    const form = within(await screen.findByRole("form", { name: "Modifier « TP 2 »" }));
    const field = form.getByLabelText("Durée, en heures");

    await user.clear(field);
    await user.type(field, "une heure");
    await user.click(form.getByRole("button", { name: "Enregistrer" }));
    expect(form.getByRole("alert")).toHaveTextContent("Écris par exemple 1,5 ou 1 h 30 ou 45 min.");
    expect(field).toHaveFocus();
    expect(field).toHaveAccessibleDescription(/Écris par exemple/);
    expect(state.requests.some((r) => r.method === "PUT")).toBe(false);

    await user.clear(field);
    await user.type(field, "1 h 30");
    expect(form.queryByRole("alert")).toBeNull();
    await user.click(form.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(state.requests.find((r) => r.method === "PUT")?.body).toMatchObject({ estimate_minutes: 90 });
    });
  });

  it("supprime après confirmation", async () => {
    const state = installFakeApi({ loggedIn: true, courses: [ML], assessments: [homework()] });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^TP 2 Machine/ }));
    await user.click(await screen.findByRole("button", { name: "Supprimer" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Supprimer « TP 2 » ?" });
    expect(dialog).toHaveTextContent("Sa tâche disparaît aussi de ta liste.");
    expect(state.assessments).toHaveLength(1); // rien avant la confirmation
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));

    expect(await screen.findByText("Rien à rendre pour l'instant.")).toBeVisible();
    expect(state.assessments).toEqual([]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("supprime un cours et ses évaluations après confirmation, et refuse un doublon", async () => {
    const state = installFakeApi({
      loggedIn: true,
      courses: [ML, ALGO],
      assessments: [homework(), homework({ id: "a2", course_id: "c2", title: "Exos" })],
    });
    renderApp("/academic");
    const user = userEvent.setup();

    await user.click(await screen.findByText("Mes cours"));
    await user.click(screen.getByRole("button", { name: "Ajouter un cours" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Ajouter un cours" }));
    await user.type(sheet.getByLabelText("Nom du cours"), "algo");
    await user.click(sheet.getByRole("button", { name: "Ajouter" }));
    expect(await sheet.findByText("Tu as déjà un cours de ce nom.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Fermer" }));
    const lose = await screen.findByRole("alertdialog", { name: "Fermer sans enregistrer ?" });
    await user.click(within(lose).getByRole("button", { name: "Fermer" }));

    await user.click(await screen.findByRole("button", { name: "Supprimer le cours Machine Learning" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Supprimer « Machine Learning » ?" });
    expect(dialog).toHaveTextContent("leurs tâches sont supprimés aussi");
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));

    await waitFor(() => {
      expect(screen.queryByText("TP 2")).toBeNull();
    });
    expect(screen.getByText("Exos")).toBeInTheDocument();
    expect(state.courses).toEqual([ALGO]);
    expect(state.assessments.map((a) => a.id)).toEqual(["a2"]);
  });

  it("s'ouvre depuis la barre latérale", async () => {
    installFakeApi({ loggedIn: true, courses: [ML] });
    renderApp("/");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("link", { name: "Cours" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Cours" })).toBeVisible();
  });

  it("n'a pas de défaut d'accessibilité détectable", async () => {
    installFakeApi({
      loggedIn: true,
      courses: [ML],
      assessments: [homework(), homework({ id: "a2", title: "Rapport", due_on: "2026-11-10" })],
    });
    renderApp("/academic");
    const user = userEvent.setup();
    await screen.findByRole("list", { name: "En retard" });
    await user.click(screen.getByText("Mes cours"));
    const page = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(page.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);

    await user.click(screen.getByRole("button", { name: /^TP 2 Machine/ }));
    await user.click(await screen.findByRole("button", { name: "Modifier" }));
    await screen.findByRole("form", { name: "Modifier « TP 2 »" });
    const sheet = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(sheet.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
