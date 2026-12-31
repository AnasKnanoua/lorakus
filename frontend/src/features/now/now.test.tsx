/**
 * « Commence maintenant » (PR 65a), contre le faux backend : arriver d'une notification (même
 * ancienne), répondre, terminer en deux temps, et les rappels qui n'ont plus rien à demander.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it, vi } from "vitest";

import { installFakeApi, type FakeReminderDetail, type FakeState } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

// Page ouverte par le rappel de révision, chargée à la demande : la charger d'avance.
import "@/features/revision/RevisionScreen";

const ID = "11111111-2222-3333-4444-555555555555";
const TASK = {
  id: "t1",
  title: "CSEC507 : rapport",
  due_on: "2026-11-26",
  days_left: 3,
  estimate_minutes: 180,
  open_steps: 0,
};
const REMINDER: FakeReminderDetail = {
  id: ID,
  module: "focus",
  title: "À rendre dans 3 jours",
  body: "CSEC507 : rapport · jeudi 26 novembre 2026. Pas encore commencé.",
  url: "/today",
  created_at: "2026-11-23T05:00:00Z",
  state: "open",
  returns_at: null,
  invitation: false,
  task: TASK,
};

function arrive(overrides: Partial<FakeReminderDetail> = {}, fake: Partial<FakeState> = {}, path = `/today?signal=${ID}`) {
  const state = installFakeApi({
    loggedIn: true,
    reminderDetails: new Map([[ID, { ...REMINDER, ...overrides }]]),
    ...fake,
  });
  return { state, user: userEvent.setup(), ...renderApp(path) };
}

const heading = (name: string | RegExp) => screen.findByRole("heading", { level: 1, name });
const button = (name: string) => screen.getByRole("button", { name });
const posts = (state: FakeState) => state.requests.filter((r) => r.method === "POST").map((r) => r.path);

describe("arriver d'une notification", () => {
  it("l'adresse des notifications déjà reçues ouvre une seule chose à commencer", async () => {
    const { router, state } = arrive();
    expect(await heading("Commence maintenant CSEC507 : rapport")).toBeVisible();
    expect(router.state.location.pathname).toBe("/maintenant");
    expect(router.state.location.search).toEqual({ signal: ID });
    expect(screen.getByText(/^Pour jeudi 26 novembre.*, dans 3 jours\.$/)).toBeVisible();
    expect(screen.getByText("Environ 3 h.", { exact: false })).toBeVisible();
    expect(posts(state)).toEqual([]); // ouvrir ne répond pas à ta place
    expect((await axe.run(document.body)).violations).toEqual([]);
  });

  it("Ma journée sans rappel reste Ma journée", async () => {
    installFakeApi({ loggedIn: true });
    const { router } = renderApp("/today");
    expect(await heading("Ma journée")).toBeVisible();
    expect(router.state.location.pathname).toBe("/today");
  });

  it("un retard est dit comme un retard", async () => {
    arrive({ task: { ...TASK, due_on: "2026-11-22", days_left: -1, estimate_minutes: null } });
    expect(await screen.findByText(/^En retard, c'était pour dimanche 22 novembre.*, hier\.$/)).toBeVisible();
  });

  it("un rappel qui a sa propre page l'ouvre", async () => {
    const { router } = arrive({ url: "/revisions", module: "revision", task: null }, { revisionEnabled: true });
    expect(await heading("Révisions")).toBeVisible();
    expect(router.state.location.pathname).toBe("/revisions");
  });

  it("n'ouvre jamais une adresse hors de l'application", async () => {
    const { router } = arrive({ url: "//ailleurs.example", task: null });
    expect(await heading("À rendre dans 3 jours")).toBeVisible();
    expect(router.state.location.pathname).toBe("/maintenant");
  });
});

const AFTER_CLASS = "2026-11-23T14:30:00Z"; // 17 h 30 à Ankara
const comeback = (at: string, why: string | null = "quand ton agenda se libère") => ({
  returns_at: at,
  why,
  notify_at: at,
});

describe("répondre", () => {
  it("« Je commence » arrête le rappel, sans toucher à la tâche", async () => {
    const { state, user } = arrive();
    await heading(/Commence maintenant/);
    await user.click(button("Je commence"));
    const title = await heading("C'est parti.");
    expect(title).toHaveFocus();
    expect(screen.getByText(/Plus de notification pour ce rappel/)).toBeVisible();
    expect(posts(state)).toEqual([`/api/v1/notifications/cards/${ID}/started`]);
  });

  it("« Plus tard » dit l'heure du retour, dans le fuseau du compte", async () => {
    const { state, user } = arrive({}, { later: () => comeback(AFTER_CLASS), timezone: "Europe/Istanbul" });
    await heading(/Commence maintenant/);
    await user.click(button("Plus tard"));
    expect(await heading("D'accord, plus tard.")).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(
      /^Nouvelle notification .*à 17:30 Quand ton agenda se libère\.$/,
    );
    expect(posts(state)).toEqual([`/api/v1/notifications/cards/${ID}/later`]);
    expect((await axe.run(document.body)).violations).toEqual([]);
  });

  it("une chose proposée pendant le temps libre se refuse pour la journée", async () => {
    const { state, user } = arrive({ invitation: true, title: "Tu as du temps : CSEC507", body: "3 h" });
    await heading("Commence maintenant CSEC507 : rapport");
    expect((await axe.run(document.body)).violations).toEqual([]);
    await user.click(button("Pas aujourd'hui"));
    expect(await heading("D'accord.")).toHaveFocus();
    expect(screen.getByText("Plus aucune proposition avant demain.")).toBeVisible();
    expect(posts(state)).toEqual([`/api/v1/notifications/cards/${ID}/close`]);
  });

  it("« Pas aujourd'hui » n'existe ni sur un autre rappel, ni une fois répondu", async () => {
    const { unmount } = arrive();
    await heading(/Commence maintenant/);
    expect(screen.queryByRole("button", { name: "Pas aujourd'hui" })).toBeNull();
    unmount();
    arrive({ invitation: true, state: "over" });
    await heading(/Toujours à faire/);
    expect(screen.queryByRole("button", { name: "Pas aujourd'hui" })).toBeNull();
  });

  it("une autre heure se choisit en un geste, et l'emporte", async () => {
    const asked: (string | null)[] = [];
    const { user } = arrive(
      {},
      {
        timezone: "Europe/Istanbul",
        later: (hour) => {
          asked.push(hour);
          if (hour === "23:59") return null;
          return comeback(hour === null ? AFTER_CLASS : "2026-11-23T18:00:00Z", hour === null ? undefined : null);
        },
      },
    );
    await heading(/Commence maintenant/);
    await user.click(button("Plus tard"));
    await user.click(await screen.findByRole("button", { name: "Autre heure" }));
    const field = screen.getByLabelText("Autre heure");
    await user.type(field, "23:59");
    await user.click(button("Choisir"));
    expect(await screen.findByRole("alert")).toHaveTextContent("s'arrête avant cette heure");
    await user.clear(field);
    await user.type(field, "21:00");
    await user.click(button("Choisir"));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/^Nouvelle notification .*à 21:00$/);
    });
    expect(asked).toEqual([null, "23:59", "21:00"]);
  });

  it.each([
    [null, /^De retour dans Ma journée .*Sans notification\.$/],
    ["2026-11-23T21:00:00Z", /Tes notifications du jour sont prises : la suivante arrivera .*à 00:00\.$/],
  ])("ne promet jamais une notification qui ne partira pas (%s)", async (notify_at, said) => {
    const { user } = arrive(
      {},
      { later: () => ({ ...comeback(AFTER_CLASS), notify_at }), timezone: "Europe/Istanbul" },
    );
    await heading(/Commence maintenant/);
    await user.click(button("Plus tard"));
    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent(said);
    expect(status).not.toHaveTextContent("Nouvelle notification");
  });

  it("« Plus tard » ne promet pas un retour après l'expiration", async () => {
    const { user } = arrive();
    await heading(/Commence maintenant/);
    await user.click(button("Plus tard"));
    expect(await screen.findByText(/ne reviendra pas/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Autre heure" })).toBeNull();
  });

  it("une réponse perdue le dit et laisse réessayer", async () => {
    const { state, user } = arrive();
    await heading(/Commence maintenant/);
    const kept = state.reminderDetails;
    state.reminderDetails = new Map();
    await user.click(button("Je commence"));
    expect(await screen.findByRole("alert")).toHaveTextContent("n'a pas confirmé ta réponse");
    state.reminderDetails = kept;
    await user.click(button("Je commence"));
    expect(await heading("C'est parti.")).toBeVisible();
  });
});

describe("un rappel sans tâche (« rappelle-moi de… »)", () => {
  const WATER = { module: "core", title: "Boire de l'eau", body: "Tu m'as demandé de te le rappeler à 15:00.", task: null };

  it("a les mêmes réponses : « C'est fait » ferme le rappel", async () => {
    const { state, user } = arrive(WATER);
    expect(await heading("Boire de l'eau")).toBeVisible();
    expect(screen.getByText(WATER.body)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Je commence" })).toBeNull();
    expect(posts(state)).toEqual([]);
    expect((await axe.run(document.body)).violations).toEqual([]);
    await user.click(button("C'est fait"));
    expect(await heading("C'est noté.")).toHaveFocus();
    expect(posts(state)).toEqual([`/api/v1/notifications/cards/${ID}/close`]);
  });

  it("« Plus tard » dit l'heure et la raison, et laisse en choisir une autre", async () => {
    const { state, user } = arrive(WATER, { later: () => comeback(AFTER_CLASS), timezone: "Europe/Istanbul" });
    await heading("Boire de l'eau");
    await user.click(button("Plus tard"));
    expect(await heading("D'accord, plus tard.")).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(/à 17:30 Quand ton agenda se libère\.$/);
    expect(button("Autre heure")).toBeVisible();
    expect(posts(state)).toEqual([`/api/v1/notifications/cards/${ID}/later`]);
  });

  it("une réponse perdue le dit et laisse réessayer", async () => {
    const { state, user } = arrive(WATER);
    await heading("Boire de l'eau");
    state.reminderDetails = new Map();
    await user.click(button("C'est fait"));
    expect(await screen.findByRole("alert")).toHaveTextContent("n'a pas confirmé ta réponse");
    expect(button("Plus tard")).toBeEnabled();
  });

  it.each([
    ["closed" as const, "Tu as déjà répondu à ce rappel."],
    ["over" as const, "Ce rappel est passé."],
  ])("%s : plus rien à répondre", async (status, said) => {
    arrive({ ...WATER, state: status });
    expect(await screen.findByText(said)).toBeVisible();
    expect(screen.queryByRole("button", { name: "C'est fait" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Plus tard" })).toBeNull();
  });
});

describe("j'ai fini", () => {
  it("rien n'est terminé avant la seconde réponse, et on peut revenir", async () => {
    const { state, user } = arrive({ task: { ...TASK, open_steps: 2 } });
    await heading(/Commence maintenant/);
    await user.click(button("J'ai fini"));
    expect(await heading("Terminer « CSEC507 : rapport » ?")).toHaveFocus();
    expect(screen.getByText(/termine la tâche, avec ses 2 étapes restantes\./)).toBeVisible();
    expect(posts(state)).toEqual([]);
    expect((await axe.run(document.body)).violations).toEqual([]);
    await user.click(button("Pas encore fini"));
    expect(await heading(/Commence maintenant/)).toHaveFocus();
    expect(posts(state)).toEqual([]);
  });

  it.each([
    ["1 h 30", 90],
    ["Sans préciser", null],
  ])("« %s » termine la tâche avec ce temps", async (label, minutes) => {
    const { state, user } = arrive();
    await heading(/Commence maintenant/);
    await user.click(button("Je commence"));
    await heading("C'est parti.");
    await user.click(button("J'ai fini"));
    await user.click(within(await screen.findByRole("group", { name: "Temps passé" })).getByRole("button", { name: label }));
    expect(await heading("C'est terminé. Bravo.")).toBeVisible();
    const sent = state.requests.filter((r) => r.path === "/api/v1/planning/tasks/t1/complete");
    expect(sent.map((r) => r.body)).toEqual([{ actual_minutes: minutes }]);
  });

  it("« Annuler » rend le rappel et ses réponses", async () => {
    const { state, user } = arrive();
    await heading(/Commence maintenant/);
    await user.click(button("J'ai fini"));
    await user.click(button("1 h"));
    await heading("C'est terminé. Bravo.");
    await user.click(button("Annuler"));
    expect(await heading(/Commence maintenant/)).toHaveFocus();
    expect(button("J'ai fini")).toBeVisible();
    expect(posts(state).at(-1)).toBe("/api/v1/planning/tasks/t1/reopen");
  });

  it("une tâche supprimée entre-temps : la page le dit", async () => {
    const { state, user } = arrive();
    await heading(/Commence maintenant/);
    await user.click(button("J'ai fini"));
    state.reminderDetails.set(ID, { ...REMINDER, state: "gone", task: null });
    await user.click(await screen.findByRole("button", { name: "1 h" }));
    expect(await heading("Cette tâche n'existe plus.")).toBeVisible();
  });

  it("un échec attend la relecture du rappel avant de proposer de réessayer", async () => {
    const { state, user, queryClient } = arrive();
    await heading(/Commence maintenant/);
    await user.click(button("J'ai fini"));
    state.reminderDetails = new Map();
    let reread = () => {};
    const invalidate = vi.spyOn(queryClient, "invalidateQueries").mockReturnValue(
      new Promise((resolve) => {
        reread = resolve;
      }),
    );
    await user.click(await screen.findByRole("button", { name: "1 h" }));
    await waitFor(() => {
      expect(invalidate).toHaveBeenCalled();
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(button("1 h")).toBeDisabled();
    reread();
    expect(await screen.findByRole("alert")).toBeVisible();
  });
});

describe("anciennes notifications", () => {
  it.each([
    ["done" as const, TASK, "C'est déjà terminé."],
    ["gone" as const, null, "Cette tâche n'existe plus."],
  ])("%s : plus rien à répondre, sauf aller à Ma journée", async (status, task, title) => {
    const { user, router } = arrive({ state: status, task });
    expect(await heading(title)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Je commence" })).toBeNull();
    expect(screen.queryByRole("button", { name: "J'ai fini" })).toBeNull();
    await user.click(screen.getByRole("link", { name: "Voir ma journée" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/today");
    });
    expect(router.state.location.search).toEqual({});
  });

  it.each(["closed" as const, "over" as const])("%s : on peut encore finir, plus reporter", async (status) => {
    arrive({ state: status });
    expect(await heading("Toujours à faire CSEC507 : rapport")).toBeVisible();
    expect(button("J'ai fini")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Plus tard" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Je commence" })).toBeNull();
  });

  it("un rappel inconnu, ou celui d'un autre compte", async () => {
    arrive({}, { reminderDetails: new Map() });
    expect(await heading("Ce rappel n'existe plus.")).toBeVisible();
  });
});
