/**
 * Rappels « À noter » de Ma journée (P5), contre le faux backend : affichés = vus, « OK »,
 * « Plus tard », « Pourquoi ? », rien quand il n'y en a pas.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { installFakeApi, type FakeReminder, type FakeReminderWhy } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

// Page ouverte par « Ouvrir », chargée à la demande : la charger d'avance (temps de test).
import "@/features/revision/RevisionScreen";

const HOMEWORK: FakeReminder = {
  id: "r1",
  module: "focus",
  title: "À rendre dans 3 jours",
  body: "CSEC507 : rapport · jeudi 26 novembre 2026. Pas encore commencé.",
  url: "/today",
  created_at: "2026-11-23T05:00:00Z",
};
const EXAM: FakeReminder = { ...HOMEWORK, id: "r2", title: "À rendre demain", body: "Partiel · mardi" };

const WHY: FakeReminderWhy = {
  module: "focus",
  rule: "Sergent : une tâche à rendre dans 3 jours ou moins, sans étape terminée, donne un seul rappel.",
  facts: [
    { label: "Tâche", value: "CSEC507 : rapport", source: "Cours", measured: true },
    { label: "Durée estimée", value: "3 h", source: "Planning", measured: false },
  ],
  status: "done",
  outcome: "ignored_24h",
  created_at: "2026-11-23T05:00:00Z",
  interventions: [
    { level: 1, channel: "app", reason: "new", at: "2026-11-23T05:01:00Z", delivered: 0, failed: 0 },
    { level: 2, channel: "push", reason: "ignored_24h", at: "2026-11-24T06:00:00Z", delivered: 2, failed: 0 },
  ],
};

describe("à noter", () => {
  it("affiche les rappels en tête de la journée et les marque comme vus", async () => {
    const state = installFakeApi({ loggedIn: true, reminders: [HOMEWORK, EXAM] });
    renderApp("/today");

    const list = within(await screen.findByRole("list", { name: "À noter" }));
    const items = list.getAllByRole("listitem");
    expect(items.map((li) => li.firstElementChild?.textContent)).toEqual(["À rendre dans 3 jours", "À rendre demain"]);
    expect(list.getByText(HOMEWORK.body)).toBeVisible();
    // Affichée = vue : aucune notification ne suivra. Une seule fois par carte.
    await waitFor(() => {
      expect(state.requests.filter((r) => r.path.endsWith("/seen")).map((r) => r.path)).toEqual([
        "/api/v1/notifications/cards/r1/seen",
        "/api/v1/notifications/cards/r2/seen",
      ]);
    });
    const results = await axe.run(document.body);
    expect(results.violations).toEqual([]);
  });

  it("un rappel qui vise une autre page a un bouton « Ouvrir », les autres non", async () => {
    installFakeApi({
      loggedIn: true,
      revisionEnabled: true,
      reminders: [HOMEWORK, { ...HOMEWORK, id: "r3", module: "revision", title: "Session de révision", url: "/revisions" }],
    });
    const { router } = renderApp("/today");
    const list = within(await screen.findByRole("list", { name: "À noter" }));
    const links = list.getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["/revisions"]);
    await userEvent.setup().click(list.getByRole("link", { name: "Ouvrir : Session de révision" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Révisions" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/revisions");
  });

  it.each(["https://ailleurs.example/x", "//ailleurs.example", "javascript:alert(1)"])(
    "n'ouvre jamais une adresse hors de l'application (%s)",
    async (url) => {
      installFakeApi({ loggedIn: true, reminders: [{ ...HOMEWORK, url }] });
      renderApp("/today");
      const list = within(await screen.findByRole("list", { name: "À noter" }));
      expect(list.queryByRole("link")).toBeNull();
    },
  );

  it("OK ferme la carte, Plus tard la remplace", async () => {
    const at = "2026-11-23T14:30:00Z";
    const state = installFakeApi({
      loggedIn: true,
      reminders: [HOMEWORK, EXAM],
      later: () => ({ returns_at: at, why: "quand ton agenda se libère", notify_at: at }),
    });
    renderApp("/today");
    const user = userEvent.setup();

    const cards = within(await screen.findByRole("list", { name: "À noter" })).getAllByRole("listitem");
    const first = within(cards[0] as HTMLElement);
    expect(cards[0]).toHaveTextContent("CSEC507");
    await user.click(first.getByRole("button", { name: "OK" }));
    await waitFor(() => {
      expect(screen.queryByText(HOMEWORK.body)).toBeNull();
    });
    const second = within(screen.getByRole("list", { name: "À noter" }));
    await user.click(second.getByRole("button", { name: "Plus tard" }));
    expect(await second.findByRole("status")).toHaveTextContent(/^Nouvelle notification .* Quand ton agenda se libère\.$/);
    expect(second.queryByText(EXAM.body)).toBeNull(); // la réponse a pris la place de la carte
    expect(state.requests.map((r) => r.path)).toEqual(
      expect.arrayContaining(["/api/v1/notifications/cards/r1/close", "/api/v1/notifications/cards/r2/later"]),
    );
    // Une carte n'est marquée vue qu'une fois, même relue après chaque réponse.
    expect(state.requests.filter((r) => r.path.endsWith("/seen"))).toHaveLength(2);
  });

  it("deux « Plus tard » à la suite : chaque rappel garde sa réponse, à sa place", async () => {
    // Le cas d'Anas : « boire de l'eau » puis la révision. La première réponse s'effaçait.
    const WATER = { ...HOMEWORK, id: "r1", module: "core", title: "Boire de l'eau", body: "Demandé à 15:00." };
    const REVISION = { ...HOMEWORK, id: "r3", module: "revision", title: "Session de révision", url: "/revisions" };
    const hours = ["2026-11-23T13:05:00Z", "2026-11-23T13:20:00Z"]; // 16 h 05 et 16 h 20 à Ankara
    const state = installFakeApi({
      loggedIn: true,
      reminders: [WATER, REVISION, EXAM],
      later: (hour) => {
        const at = hour === null ? (hours.shift() ?? "") : "2026-11-23T18:00:00Z";
        return { returns_at: at, why: hour === null ? "rien dans ton agenda à ce moment" : null, notify_at: at };
      },
    });
    const { queryClient } = renderApp("/today");
    const user = userEvent.setup();
    const list = within(await screen.findByRole("list", { name: "À noter" }));
    const item = (index: number) => list.getAllByRole("listitem")[index] as HTMLElement;
    const reads = () => state.requests.filter((r) => r.path === "/api/v1/notifications/cards").length;

    await user.click(within(item(0)).getByRole("button", { name: "Plus tard" }));
    await within(item(0)).findByRole("status");
    expect(within(item(0)).getByText("Boire de l'eau")).toHaveFocus();
    await user.click(within(item(1)).getByRole("button", { name: "Plus tard" }));
    await within(item(1)).findByRole("status");
    await waitFor(() => {
      expect(reads()).toBeGreaterThan(2);
    });
    expect(list.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^Boire de l'eauNouvelle notification .*à 16:05 Rien dans ton agenda à ce moment\.Autre heure$/),
      expect.stringMatching(/^Session de révisionNouvelle notification .*à 16:20 Rien dans ton agenda à ce moment\.Autre heure$/),
      expect.stringContaining("Partiel"),
    ]);
    expect((await axe.run(document.body)).violations).toEqual([]);

    // Une autre heure ne change que sa carte.
    await user.click(within(item(0)).getByRole("button", { name: "Autre heure" }));
    await user.type(within(item(0)).getByLabelText("Autre heure"), "21:00");
    await user.click(within(item(0)).getByRole("button", { name: "Choisir" }));
    await waitFor(() => {
      expect(within(item(0)).getByRole("status")).toHaveTextContent(/à 21:00$/);
    });
    expect(within(item(1)).getByRole("status")).toHaveTextContent(/à 16:20/);

    // Revenue à son heure, la carte reprend sa place et ses boutons.
    state.reminders = [REVISION, EXAM];
    await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    await waitFor(() => {
      expect(list.getByRole("link", { name: "Ouvrir : Session de révision" })).toBeVisible();
    });
    expect(list.getAllByRole("status")).toHaveLength(1);
  });

  it("un « Plus tard » perdu laisse la carte et le dit", async () => {
    const state = installFakeApi({ loggedIn: true, reminders: [HOMEWORK] });
    renderApp("/today");
    const user = userEvent.setup();
    const list = within(await screen.findByRole("list", { name: "À noter" }));
    state.reminders = [];
    await user.click(list.getByRole("button", { name: "Plus tard" }));
    expect(await screen.findByText("Ta réponse n'a pas pu être enregistrée. Réessaie.")).toBeVisible();
    expect(list.getByText(HOMEWORK.body)).toBeVisible();
  });

  it("explique un rappel : règle, faits, décisions, sans modèle de langage", async () => {
    installFakeApi({ loggedIn: true, reminders: [HOMEWORK], reminderWhy: new Map([["r1", WHY]]) });
    renderApp("/today");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Pourquoi ce rappel : À rendre dans 3 jours ?" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Pourquoi ce rappel ?" }));
    expect(await dialog.findByText(WHY.rule)).toBeVisible();
    expect(dialog.getByText("Durée estimée")).toBeVisible();
    expect(dialog.getByText(/· Planning, estimé/)).toBeVisible();
    expect(dialog.getByText(/notification, reçue par 2 appareils/)).toBeVisible();
    // Heures dans le fuseau du compte (Ankara, UTC+3), pas dans celui de l'appareil.
    expect(dialog.getByText("lundi 08:01")).toBeVisible();
    expect(dialog.getByText("mardi 09:00")).toBeVisible();
    expect(dialog.getByText("Une notification est partie ; il n'y en aura pas d'autre.")).toBeVisible();
    expect(dialog.getByText(/aucun modèle de langage/)).toBeVisible();
    const results = await axe.run(document.body);
    expect(results.violations).toEqual([]);
  });

  it("ne montre rien quand il n'y a rien à noter", async () => {
    installFakeApi({ loggedIn: true, reminders: [] });
    renderApp("/today");
    expect(await screen.findByRole("heading", { level: 1, name: "Ma journée" })).toBeVisible();
    await screen.findByRole("list", { name: "Échéances des 7 prochains jours" }).catch(() => undefined);
    expect(screen.queryByRole("list", { name: "À noter" })).toBeNull();
    expect(screen.queryByText("À noter")).toBeNull();
  });
});
