/**
 * Page « Ma journée » (PR 47 et 49, D-AC), contre le faux backend : maintenant, retards, suite
 * de la journée (agenda, pauses et plan proposé), heures dans le fuseau du compte, ce qui est
 * replié, terminer une tâche.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { clockTime } from "@/lib/format";
import { emptyToday, installFakeApi, type FakeToday } from "@/test/fakeApi";

import { names } from "./moments";
import { ORGANISE_MESSAGE } from "./TodayScreen";
import { renderApp } from "@/test/renderApp";

type Task = FakeToday["overdue"][number];

function task(overrides: Partial<Task> = {}): Task {
  return {
    id: "t1",
    title: "Machine Learning : TP 2",
    due_on: "2026-11-20",
    days_left: 2,
    overdue: false,
    estimate_minutes: 180,
    priority: 2,
    module: "academic",
    group: { id: "c1", name: "Machine Learning" },
    open_steps: 0,
    ...overrides,
  };
}

const REPORT = task({ id: "t2", title: "Rapport", due_on: "2026-11-16", days_left: -2, overdue: true, module: null, group: null });
const ERRAND = task({ id: "t3", title: "Courses", due_on: null, days_left: null, estimate_minutes: null, module: null, group: null });

// 07:30 à Ankara (UTC+3). Les heures ci-dessous sont en UTC : 06:00Z = 09:00 à Ankara.
// Cadre du jour : de 8 h à 22 h à Ankara.
const FRAME: FakeToday["frame"] = {
  off: false,
  proposed: false,
  starts_at: "2026-11-18T05:00:00Z",
  ends_at: "2026-11-18T19:00:00Z",
  breaks: [],
};
const FULL = emptyToday({
  frame: FRAME,
  note: null,
  agenda: [
    { title: "Jour férié", location: null, all_day: true, starts_at: null, ends_at: null, module: "calendars" },
    {
      title: "Machine Learning",
      location: "B-104",
      all_day: false,
      starts_at: "2026-11-18T06:00:00Z",
      ends_at: "2026-11-18T09:00:00Z",
      module: "calendars",
    },
    {
      title: "Réveil musculaire",
      location: null,
      all_day: false,
      starts_at: "2026-11-18T03:00:00Z",
      ends_at: "2026-11-18T04:00:00Z",
      module: "calendars",
    },
    {
      title: "Petit-déjeuner",
      location: null,
      all_day: false,
      starts_at: "2026-11-18T04:00:00Z",
      ends_at: "2026-11-18T04:45:00Z",
      module: "calendars",
    },
  ],
  plan: [
    { task: REPORT, starts_at: "2026-11-18T05:00:00Z", ends_at: "2026-11-18T06:00:00Z", minutes: 60 },
    { task: task(), starts_at: "2026-11-18T09:00:00Z", ends_at: "2026-11-18T10:30:00Z", minutes: 90 },
  ],
  planned_minutes: 150,
  unplanned: [{ task: task(), minutes: 90 }],
  unestimated: [ERRAND],
  overdue: [REPORT],
  upcoming: [task()],
});

/** Le texte de chaque ligne d'une liste, espaces réduits. */
const texts = (list: HTMLElement) =>
  within(list)
    .getAllByRole("listitem", { hidden: true })
    .map((li) => li.textContent.replace(/\s+/g, " ").trim());
const rest = () => screen.findByRole("list", { name: "La suite de la journée" });

describe("le nom d'une tâche", () => {
  const MATHS = { id: "g1", name: "Maths" };

  it("lit le rang d'une séance de révision à part", () => {
    const named = (title: string, group: Task["group"] = MATHS) => names({ title, group });
    expect(named("Réviser Maths : Contrôle (2 sur 4)")).toEqual({ title: "Réviser Contrôle", from: "Maths", rank: "2 sur 4" });
    expect(named("Réviser Quiz (1 sur 2)", null)).toEqual({ title: "Réviser Quiz", from: undefined, rank: "1 sur 2" });
    // Rien d'autre n'est touché : une tâche à lui garde son titre entier.
    for (const title of ["Réviser le contrôle", "Lire (2 sur 4)", "Réviser (2 sur 4)", "Réviser Contrôle (a sur 4)"]) {
      expect(named(title)).toEqual({ title, from: "Maths", rank: undefined });
    }
  });
});

describe("ma journée", () => {
  it("écrit les heures dans le fuseau du compte, pas dans celui de l'appareil", () => {
    expect(clockTime("2026-11-18T06:00:00Z", "Europe/Istanbul")).toBe("09:00");
    expect(clockTime("2026-11-18T06:00:00Z", "America/New_York")).toBe("01:00");
    expect(clockTime("2026-11-18T21:30:00Z", "Europe/Istanbul")).toBe("00:30");
  });

  it("montre maintenant à part, puis la suite dans l'ordre des heures", async () => {
    installFakeApi({ loggedIn: true, today: FULL });
    renderApp("/today");

    expect(texts(await rest())).toEqual([
      "Jour férié journée",
      "Rapport 1 h · en retard 08:00",
      "Machine Learning B-104 09:00",
      "TP 2 Machine Learning · 1 h 30 12:00",
    ]);
    expect(screen.getByText("Mercredi 18 novembre")).toBeVisible();
    // Il est 07:30 : le petit-déjeuner (07:00 – 07:45) est en cours, le réveil est passé.
    const now = within(screen.getByRole("region", { name: "Maintenant" }));
    expect(now.getByRole("heading", { name: "Petit-déjeuner" })).toBeVisible();
    expect(now.getByText("Jusqu'à 07:45")).toBeVisible();
    expect(now.queryByRole("button")).toBeNull(); // un créneau ne se termine pas
    expect(screen.getByText("en retard")).toHaveClass("text-danger");
    expect(screen.getByText("Travail de 08:00 à 22:00.")).toBeVisible();
  });

  it("replie ce qui est passé et ce qui ne presse pas", async () => {
    installFakeApi({ loggedIn: true, today: FULL });
    renderApp("/today");
    await rest();
    const user = userEvent.setup();

    expect(screen.getByText("Réveil musculaire")).not.toBeVisible();
    await user.click(screen.getByText("Déjà passé"));
    expect(screen.getByText("Réveil musculaire")).toBeVisible();
    expect(texts(screen.getByRole("list", { name: "Déjà passé" }))).toEqual(["Réveil musculaire 06:00"]);

    await user.click(screen.getByText("À finir un autre jour"));
    expect(screen.getByText(/tu n'as rien à faire/)).toBeVisible();
    expect(texts(screen.getByRole("list", { name: "À finir un autre jour" }))).toEqual([
      "TP 2 Machine Learning · reste 1 h 30",
    ]);
    await user.click(screen.getByText("7 prochains jours"));
    expect(texts(screen.getByRole("list", { name: "7 prochains jours" }))).toEqual(["TP 2 Machine Learning vendredi"]);
  });

  it("montre en une ligne les retards que le plan ne replace pas", async () => {
    const other = task({ id: "t4", title: "Dossier de bourse", module: null, group: null, overdue: true, days_left: -1, due_on: "2026-11-17" });
    installFakeApi({ loggedIn: true, today: { ...FULL, overdue: [REPORT, other] } });
    renderApp("/today");
    const user = userEvent.setup();

    // « Rapport » a déjà son heure dans la suite : il n'est pas compté deux fois.
    await user.click(await screen.findByRole("button", { name: "1 en retard" }));
    const late = await screen.findByRole("list", { name: "En retard" });
    expect(texts(late)).toEqual(["Dossier de bourse hier"]);
    await user.click(within(late).getByRole("button", { name: "Dossier de bourse hier" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Dossier de bourse" }));
    expect(sheet.getByText(/En retard : pour mardi 17 novembre \(hier\)/)).toHaveClass("text-danger");
  });

  it("ouvre une tâche : ce qu'on en sait, et la page de son module", async () => {
    installFakeApi({ loggedIn: true, today: FULL });
    renderApp("/today");
    const user = userEvent.setup();
    await user.click(within(await rest()).getByRole("button", { name: /^TP 2/ }));
    const sheet = within(await screen.findByRole("dialog", { name: "TP 2" }));
    expect(sheet.getByText("Machine Learning. Environ 3 h.")).toBeVisible();
    expect(sheet.getByText("Pour vendredi 20 novembre (dans 2 jours).")).toBeVisible();
    await user.click(sheet.getByRole("link", { name: "Ouvrir Cours" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Cours" })).toBeVisible();
  });

  it("le rond termine une tâche, seulement après la question", async () => {
    const api = installFakeApi({ loggedIn: true, today: FULL });
    renderApp("/today");
    const user = userEvent.setup();
    const posts = () => api.requests.filter((r) => r.method === "POST");

    await user.click(await screen.findByRole("button", { name: "Terminer Rapport" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Terminer « Rapport » ?" }));
    expect(sheet.getByText("Ça t'a pris combien de temps ?")).toBeVisible();
    expect(posts()).toEqual([]);
    await user.click(sheet.getByRole("button", { name: "1 h 30" }));
    await user.click(sheet.getByRole("button", { name: "Terminer" }));

    await waitFor(() => {
      expect(screen.queryByText("Rapport")).toBeNull();
    });
    expect(posts().map((r) => [r.path, r.body])).toEqual([
      ["/api/v1/planning/tasks/t2/complete", { actual_minutes: 90 }],
    ]);
  });

  it("« Annuler » remet la tâche là où elle était, sur une autre page comprise", async () => {
    const api = installFakeApi({ loggedIn: true, today: FULL });
    renderApp("/today");
    const user = userEvent.setup();
    const finish = async () => {
      await user.click(await screen.findByRole("button", { name: "Terminer Rapport" }));
      await user.click(await screen.findByRole("button", { name: "Terminer" }));
      await waitFor(() => {
        expect(screen.queryByRole("button", { name: "Terminer Rapport" })).toBeNull();
      });
      expect(screen.getByText("Terminé : Rapport")).toBeVisible();
    };
    await finish();
    await user.click(screen.getByRole("button", { name: "Annuler" }));
    expect(await screen.findByText("C'est de nouveau à faire.")).toBeVisible();
    expect(await screen.findByRole("button", { name: "Terminer Rapport" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Annuler" })).toBeNull();

    await finish();
    await user.click(within(screen.getByRole("navigation", { name: "Aller à" })).getByRole("link", { name: "Mes choses" }));
    await screen.findByRole("heading", { level: 1, name: "Mes choses" });
    await user.click(screen.getByRole("button", { name: "Annuler" }));
    expect(await screen.findByText("C'est de nouveau à faire.")).toBeVisible();
    expect(api.requests.filter((r) => r.path.endsWith("/reopen")).map((r) => r.path)).toEqual(
      Array(2).fill("/api/v1/planning/tasks/t2/reopen"),
    );
  });

  it("dit combien d'étapes se terminent avec la tâche", async () => {
    const site = { id: "p1", name: "Site : version 2" };
    const late = [
      task({ id: "a", title: "Site : version 2 : Choisir un nom", overdue: true, module: "projects", group: site, open_steps: 1 }),
      task({ id: "b", title: "Maquette", overdue: true, module: "projects", group: site, open_steps: 3 }),
    ];
    installFakeApi({ loggedIn: true, today: emptyToday({ overdue: late }) });
    renderApp("/today");
    const user = userEvent.setup();
    const ask = async (title: string) => {
      await user.click(await screen.findByRole("button", { name: "2 en retard" }));
      await user.click(await screen.findByRole("button", { name: `Terminer ${title}` }));
      const words = within(await screen.findByRole("dialog", { name: `Terminer « ${title} » ?` })).getByText(/combien de temps/);
      const said = words.textContent;
      await user.keyboard("{Escape}");
      return said;
    };
    await user.click(await screen.findByRole("button", { name: "2 en retard" }));
    // Le nom du projet est à part, même s'il contient « : » ; une étape n'a que son titre.
    expect(texts(await screen.findByRole("list", { name: "En retard" }))).toEqual([
      expect.stringMatching(/^Choisir un nom Site : version 2/),
      expect.stringMatching(/^Maquette Site : version 2/),
    ]);
    await user.keyboard("{Escape}");
    expect(await ask("Choisir un nom")).toBe("L'étape qui reste aussi. Ça t'a pris combien de temps ?");
    expect(await ask("Maquette")).toBe("Les 3 étapes qui restent aussi. Ça t'a pris combien de temps ?");
  });

  it("un échec se dit, et la tâche reste", async () => {
    installFakeApi({ loggedIn: true, today: { ...FULL, unplanned: [{ task: ERRAND, minutes: 30 }] } });
    renderApp("/today");
    await rest();
    const user = userEvent.setup();
    await user.click(screen.getByText("À finir un autre jour"));
    await user.click(screen.getByRole("button", { name: "Terminer Courses" })); // inconnue du faux serveur
    await user.click(await screen.findByRole("button", { name: "Terminer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tâche inconnue."); // la phrase du serveur
    expect(screen.getByRole("dialog")).toBeVisible();
  });

  it("un travail proposé en ce moment se termine depuis le bloc du haut", async () => {
    const block = { task: REPORT, starts_at: "2026-11-18T04:30:00Z", ends_at: "2026-11-18T05:30:00Z", minutes: 60 };
    installFakeApi({ loggedIn: true, today: emptyToday({ plan: [block] }) });
    renderApp("/today");
    const now = within(await screen.findByRole("region", { name: "Maintenant" }));
    expect(now.getByText("Proposé jusqu'à 08:30")).toBeVisible();
    await userEvent.setup().click(now.getByRole("button", { name: "J'ai fini" }));
    expect(await screen.findByRole("dialog", { name: "Terminer « Rapport » ?" })).toBeVisible();
    expect(screen.getByText("Plus rien de prévu aujourd'hui.")).toBeInTheDocument();
  });


  it("sans horaires donnés, montre ceux que Lorakus propose, sans rien demander", async () => {
    installFakeApi({
      loggedIn: true,
      today: { ...FULL, frame: { ...FRAME, proposed: true }, note: "Lorakus te propose de 8 h à 22 h.", unplanned: [] },
    });
    renderApp("/today");

    expect(await screen.findByText("Lorakus te propose de 8 h à 22 h.")).toBeVisible();
    expect(screen.queryByText(/Travail de/)).toBeNull(); // jamais présenté comme sa plage à lui
    expect(screen.queryByRole("button", { name: "Effacer mes horaires" })).toBeNull(); // rien d'enregistré
    expect(within(await rest()).getByText("Rapport")).toBeVisible();
  });

  it("sans tâche ni agenda, dit qu'il n'y a rien à proposer", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/today");

    expect(await screen.findByText("Aucune tâche à faire : rien à proposer.")).toBeVisible();
    expect(screen.getByText("Rien de prévu aujourd'hui.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Organiser" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Effacer mes horaires" })).toBeNull();
    for (const text of [/en retard/, "Déjà passé", "À finir un autre jour", "7 prochains jours"]) {
      expect(screen.queryByText(text)).toBeNull();
    }
  });

  it("organise la journée en ouvrant une conversation avec Lorakus", async () => {
    const api = installFakeApi({ loggedIn: true });
    renderApp("/today");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Organiser" }));

    const log = await screen.findByRole("log");
    await waitFor(() => {
      expect(log).toHaveTextContent(ORGANISE_MESSAGE);
    });
    const sent = api.requests.find((r) => r.path.endsWith("/messages"));
    expect(sent?.body).toEqual({ content: "Organise ma journée." });
  });

  it("dit que la conversation n'a pas pu être créée", async () => {
    const api = installFakeApi({ loggedIn: true });
    api.failNextCreate = true;
    renderApp("/today");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Organiser" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("La conversation n'a pas pu être créée.");
    expect(screen.getByRole("heading", { level: 1, name: "Ma journée" })).toBeVisible(); // on reste ici
    expect(screen.getByRole("button", { name: "Organiser" })).toBeEnabled();
  });

  it("dit que sa plage est finie et par quoi commencer demain", async () => {
    const note = "Ta plage de travail est finie. Demain, commence à 10 h par « Rapport ».";
    installFakeApi({
      loggedIn: true,
      today: emptyToday({ frame: { ...FRAME, ends_at: "2026-11-18T04:30:00Z" }, note, upcoming: [task()] }),
    });
    renderApp("/today");

    expect(await screen.findByText(note)).toBeVisible();
    expect(screen.getByRole("button", { name: "Effacer mes horaires" })).toBeVisible(); // c'est la sienne
  });

  it("montre le plan de demain quand rien n'est proposé aujourd'hui, et dit ce qui presse", async () => {
    const block = FULL.plan[0];
    if (!block) throw new Error("FULL n'a plus de bloc");
    const later = { ...block, starts_at: "2026-11-19T07:00:00Z", ends_at: "2026-11-19T08:00:00Z" };
    const warning = "Le temps manque pour « Rapport », à rendre aujourd'hui (1 h de trop).";
    installFakeApi({
      loggedIn: true,
      today: emptyToday({
        note: "Il est trop tard pour commencer aujourd'hui.",
        warning,
        tomorrow: { day: "2026-11-19", frame: { ...FRAME, proposed: true }, plan: [later] },
      }),
    });
    renderApp("/today");

    expect(texts(await screen.findByRole("list", { name: "Demain" }))).toEqual(["Rapport 1 h · en retard 10:00"]);
    expect(screen.getByRole("heading", { name: "Demain" })).toBeVisible();
    expect(screen.getByText(warning)).toHaveClass("text-danger");
  });

  it("dit qu'une nuit de travail finit le lendemain", async () => {
    installFakeApi({
      loggedIn: true,
      today: emptyToday({ note: null, frame: { ...FRAME, starts_at: "2026-11-18T12:00:00Z", ends_at: "2026-11-19T00:30:00Z" } }),
    });
    renderApp("/today");

    expect(await screen.findByText("Travail de 15:00 à 03:30 (le lendemain).")).toBeVisible();
  });

  it("montre une erreur si la journée ne se charge pas", async () => {
    installFakeApi({ loggedIn: true, today: null });
    renderApp("/today");

    expect(await screen.findByRole("alert")).toHaveTextContent("Impossible de charger ta journée.");
  });

  it("s'ouvre depuis la barre latérale, en premier", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    const user = userEvent.setup();

    const nav = within(await screen.findByRole("navigation", { name: "Navigation principale" }));
    const link = nav.getByRole("link", { name: "Ma journée" });
    const next = nav.getByRole("link", { name: "Quoi faire" });
    expect(link.compareDocumentPosition(next) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await user.click(link);

    expect(await screen.findByRole("heading", { level: 1, name: "Ma journée" })).toBeVisible();
  });

  it("montre les pauses du cadre dans le déroulé, sans les confondre avec le reste", async () => {
    installFakeApi({
      loggedIn: true,
      today: emptyToday({
        ...FULL,
        frame: {
          ...FRAME,
          breaks: [
            { kind: "sport", label: "Sport", starts_at: "2026-11-18T16:00:00Z", ends_at: "2026-11-18T17:00:00Z" },
            { kind: "meal", label: "Repas", starts_at: "2026-11-18T10:30:00Z", ends_at: "2026-11-18T10:45:00Z" },
          ],
        },
      }),
    });
    renderApp("/today");

    const lines = await rest();
    expect(texts(lines).slice(3)).toEqual(["TP 2 Machine Learning · 1 h 30 12:00", "Repas 13:30", "Sport 19:00"]);
    expect(within(lines).queryByRole("button", { name: /Repas|Sport/ })).toBeNull();
  });

  it("dit qu'un jour est sans travail, avec ou sans créneaux", async () => {
    const off: FakeToday["frame"] = { off: true, proposed: false, starts_at: null, ends_at: null, breaks: [] };
    const state = installFakeApi({
      loggedIn: true,
      today: emptyToday({ note: null, frame: off, unplanned: [{ task: task(), minutes: 180 }] }),
    });
    const view = renderApp("/today");
    expect(await screen.findByText("Pas de travail aujourd'hui : rien n'est proposé.")).toBeVisible();
    view.unmount();

    state.today = emptyToday({ note: null, frame: off, agenda: FULL.agenda });
    renderApp("/today");
    await rest();
    expect(screen.getByText("Pas de travail aujourd'hui : rien n'est proposé.")).toBeVisible();
    expect(screen.queryByText("Rien de prévu aujourd'hui.")).toBeNull();
  });

  it("dit qu'une durée est supposée, et comment la corriger", async () => {
    installFakeApi({
      loggedIn: true,
      today: emptyToday({
        plan: [{ task: ERRAND, starts_at: "2026-11-18T09:00:00Z", ends_at: "2026-11-18T10:00:00Z", minutes: 60 }],
      }),
    });
    renderApp("/today");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Courses 1 h supposée 12:00" }));
    expect(await screen.findByText(/Lorakus compte 1 h\. Dis-lui/)).toBeVisible();
  });


  it("efface le cadre du jour après confirmation", async () => {
    const state = installFakeApi({ loggedIn: true, today: FULL });
    renderApp("/today");
    const user = userEvent.setup();

    // Annuler n'efface rien.
    await user.click(await screen.findByRole("button", { name: "Effacer mes horaires" }));
    const asked = await screen.findByRole("alertdialog", { name: "Effacer tes horaires d'aujourd'hui ?" });
    await user.click(within(asked).getByRole("button", { name: "Annuler" }));
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
    });
    expect(state.clearedDays).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Effacer mes horaires" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Effacer tes horaires d'aujourd'hui ?" });
    await user.click(within(dialog).getByRole("button", { name: "Effacer" }));

    await waitFor(() => {
      expect(state.clearedDays).toEqual(["2026-11-18"]);
    });
    // La journée est relue : ses horaires oubliés, Lorakus en propose d'autres.
    expect(await screen.findByText("Lorakus te propose de 10 h à 12 h 15.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Effacer mes horaires" })).toBeNull();
  });

  it("n'a pas de défaut d'accessibilité détectable", async () => {
    installFakeApi({ loggedIn: true, today: FULL });
    const { container } = renderApp("/today");
    await rest();

    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
