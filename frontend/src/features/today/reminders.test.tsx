/**
 * Rappels de Ma journée (P5, D-AC), contre le faux backend : un seul à la fois, affiché = vu,
 * replié = pas vu, « OK », « Plus tard », « Pourquoi ? », rien quand il n'y en a pas.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installFakeApi, type FakeReminder, type FakeReminderWhy } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

// Pages chargées à la demande : les charger d'avance (temps de test).
import "@/features/revision/RevisionScreen";
import "@/features/today/TodayScreen";

afterEach(() => {
  vi.unstubAllGlobals();
});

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

/** Un instant à venir : la réponse à « Plus tard » ne vaut que jusqu'à son heure. */
const soon = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();
const clock = (iso: string) =>
  new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Istanbul" }).format(new Date(iso));

/** Déplie « 1 autre rappel » ou « 2 autres rappels ». */
async function unfold(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: /^\d autres? rappels?$/ }));
}

describe("rappels", () => {
  it("la journée les attend, pour ne pas être poussée vers le bas ; une panne ne la retient pas", async () => {
    installFakeApi({ loggedIn: true, reminders: [HOMEWORK] });
    const answer = globalThis.fetch;
    let settle: (failed: boolean) => void = () => undefined;
    const held = new Promise<boolean>((resolve) => {
      settle = resolve;
    });
    let read = false;
    vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
      const path = input instanceof Request ? new URL(input.url).pathname : "";
      if (path.endsWith("/notifications/cards") && (await held)) throw new TypeError("réseau coupé");
      const response = await answer(input);
      if (path.endsWith("/planning/today")) read = true;
      return response;
    });
    renderApp("/today");
    await waitFor(() => {
      expect(read).toBe(true);
    });
    expect(await screen.findByText(/^\p{Lu}\S+ \d+ \p{L}+/u)).toBeVisible(); // le jour est lu
    expect(screen.getByText("Chargement…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Organiser" })).toBeNull();
    settle(true);
    expect(await screen.findByRole("button", { name: "Organiser" })).toBeVisible();
  });

  it("un seul rappel à la fois ; un rappel replié n'est marqué vu qu'une fois montré", async () => {
    const state = installFakeApi({ loggedIn: true, reminders: [HOMEWORK, EXAM] });
    const { queryClient } = renderApp("/today");
    const user = userEvent.setup();
    const seen = () => state.requests.filter((r) => r.path.endsWith("/seen")).map((r) => r.path);

    const list = within(await screen.findByRole("list", { name: "Rappels" }));
    expect(list.getAllByRole("listitem")).toHaveLength(1);
    expect(list.getByText(HOMEWORK.body)).toBeVisible();
    await waitFor(() => {
      expect(seen()).toEqual(["/api/v1/notifications/cards/r1/seen"]);
    });
    // Une nouvelle lecture n'y change rien : le rappel replié garde sa notification.
    await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    expect(seen()).toHaveLength(1);
    expect((await axe.run(document.body)).violations).toEqual([]);

    const others = screen.getByRole("button", { name: "1 autre rappel" });
    expect(others).toHaveAttribute("aria-expanded", "false");
    await user.click(others);
    expect(others).toHaveAttribute("aria-expanded", "true");
    expect(list.getByText(EXAM.body)).toBeVisible();
    await waitFor(() => {
      expect(seen()).toEqual(["/api/v1/notifications/cards/r1/seen", "/api/v1/notifications/cards/r2/seen"]);
    });
    expect((await axe.run(document.body)).violations).toEqual([]);
  });

  it("fermer un rappel montre le suivant, le marque vu et y met le focus", async () => {
    const state = installFakeApi({ loggedIn: true, reminders: [HOMEWORK, EXAM] });
    renderApp("/today");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Fermer le rappel : À rendre dans 3 jours" }));
    const next = await screen.findByRole("button", { name: /^À rendre demain/ });
    await waitFor(() => {
      expect(next).toHaveFocus();
    });
    expect(screen.queryByRole("button", { name: /autres? rappels?$/ })).toBeNull();
    await waitFor(() => {
      expect(state.requests.map((r) => r.path)).toEqual(
        expect.arrayContaining(["/api/v1/notifications/cards/r1/close", "/api/v1/notifications/cards/r2/seen"]),
      );
    });
  });

  it("un rappel qui vise une autre page l'ouvre depuis sa feuille, les autres non", async () => {
    const revision = { ...HOMEWORK, id: "r3", module: "revision", title: "Session de révision", url: "/revisions" };
    installFakeApi({ loggedIn: true, revisionEnabled: true, reminders: [HOMEWORK, revision] });
    const { router } = renderApp("/today");
    const user = userEvent.setup();
    await unfold(user);
    await user.click(screen.getByRole("button", { name: /^À rendre dans 3 jours/ }));
    const sheet = await screen.findByRole("dialog", { name: "À rendre dans 3 jours" });
    expect(sheet).toHaveTextContent(HOMEWORK.body);
    expect(within(sheet).queryByRole("link")).toBeNull();
    expect((await axe.run(document.body)).violations).toEqual([]);
    await user.click(within(sheet).getByRole("button", { name: "Fermer" }));
    await user.click(screen.getByRole("button", { name: /^Session de révision/ }));
    const other = await screen.findByRole("dialog", { name: "Session de révision" });
    await user.click(within(other).getByRole("link", { name: "Ouvrir" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Révisions" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/revisions");
  });

  it.each(["https://ailleurs.example/x", "//ailleurs.example", "javascript:alert(1)"])(
    "n'ouvre jamais une adresse hors de l'application (%s)",
    async (url) => {
      installFakeApi({ loggedIn: true, reminders: [{ ...HOMEWORK, url }] });
      renderApp("/today");
      await userEvent.setup().click(await screen.findByRole("button", { name: /^À rendre dans 3 jours/ }));
      const sheet = await screen.findByRole("dialog", { name: "À rendre dans 3 jours" });
      expect(within(sheet).queryByRole("link")).toBeNull();
    },
  );

  it("OK (dans la feuille) ferme le rappel, Plus tard le remplace", async () => {
    const at = soon(60);
    const state = installFakeApi({
      loggedIn: true,
      reminders: [HOMEWORK, EXAM],
      later: () => ({ returns_at: at, why: "quand ton agenda se libère", notify_at: at }),
    });
    renderApp("/today");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^À rendre dans 3 jours/ }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "OK" }));
    await waitFor(() => {
      expect(screen.queryByText(HOMEWORK.body)).toBeNull();
    });
    const second = within(screen.getByRole("list", { name: "Rappels" }));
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
    const [first, second, chosen] = [soon(60), soon(75), soon(300)] as const;
    const hours: string[] = [first, second];
    const state = installFakeApi({
      loggedIn: true,
      reminders: [WATER, REVISION, EXAM],
      later: (hour) => {
        const at = hour === null ? (hours.shift() ?? "") : chosen;
        return { returns_at: at, why: hour === null ? "rien dans ton agenda à ce moment" : null, notify_at: at };
      },
    });
    const { queryClient } = renderApp("/today");
    const user = userEvent.setup();
    await unfold(user);
    const list = within(await screen.findByRole("list", { name: "Rappels" }));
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
      expect.stringMatching(new RegExp(`^Boire de l'eauNouvelle notification .*à ${clock(first)} Rien dans ton agenda à ce moment\\.Autre heure$`)),
      expect.stringMatching(new RegExp(`^Session de révisionNouvelle notification .*à ${clock(second)} Rien dans ton agenda à ce moment\\.Autre heure$`)),
      expect.stringContaining("Partiel"),
    ]);
    expect((await axe.run(document.body)).violations).toEqual([]);

    // Une autre heure ne change que sa carte.
    await user.click(within(item(0)).getByRole("button", { name: "Autre heure" }));
    await user.type(within(item(0)).getByLabelText("Autre heure"), "21:00");
    await user.click(within(item(0)).getByRole("button", { name: "Choisir" }));
    await waitFor(() => {
      expect(within(item(0)).getByRole("status")).toHaveTextContent(new RegExp(`à ${clock(chosen)}$`));
    });
    expect(within(item(1)).getByRole("status")).toHaveTextContent(`à ${clock(second)}`);

    // Revenue à son heure, la carte reprend sa place et ses boutons.
    state.reminders = [REVISION, EXAM];
    await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    await waitFor(() => {
      expect(list.getByRole("button", { name: /^Session de révision/ })).toBeVisible();
    });
    expect(list.getAllByRole("status")).toHaveLength(1);
  });

  it("l'heure passée, l'ancienne réponse ne réapparaît plus, même après « OK »", async () => {
    let at = "";
    const state = installFakeApi({
      loggedIn: true,
      reminders: [HOMEWORK, EXAM],
      later: () => ({ returns_at: at, why: null, notify_at: at }),
    });
    const { queryClient } = renderApp("/today");
    const user = userEvent.setup();
    const list = within(await screen.findByRole("list", { name: "Rappels" }));
    const [first] = list.getAllByRole("listitem");
    at = new Date(Date.now() + 1500).toISOString(); // l'heure arrive pendant le test
    await user.click(within(first as HTMLElement).getByRole("button", { name: "Plus tard" }));
    await list.findByRole("status");
    await new Promise((resolve) => setTimeout(resolve, 1600));
    state.reminders = [HOMEWORK, EXAM];
    await queryClient.invalidateQueries({ queryKey: ["notifications", "cards"] });
    expect(await list.findByText(HOMEWORK.body)).toBeVisible();
    expect(list.queryByRole("status")).toBeNull();
    await user.click(list.getByRole("button", { name: /^Fermer/ }));
    await waitFor(() => {
      expect(list.queryByText(HOMEWORK.title)).toBeNull();
    });
    expect(list.queryByRole("status")).toBeNull();
  });

  it("fermer la première carte ne déplace pas la réponse qui la suit", async () => {
    installFakeApi({
      loggedIn: true,
      reminders: [HOMEWORK, EXAM, { ...HOMEWORK, id: "r3", title: "Troisième", body: "Autre" }],
      later: () => ({ returns_at: soon(60), why: null, notify_at: null }),
    });
    renderApp("/today");
    const user = userEvent.setup();
    await unfold(user);
    const list = within(await screen.findByRole("list", { name: "Rappels" }));
    const item = (index: number) => list.getAllByRole("listitem")[index] as HTMLElement;
    await user.click(within(item(1)).getByRole("button", { name: "Plus tard" }));
    await list.findByRole("status");
    await user.click(within(item(0)).getByRole("button", { name: /^Fermer/ }));
    await waitFor(() => {
      expect(list.getAllByRole("listitem")).toHaveLength(2);
    });
    expect(item(0)).toHaveTextContent(/^À rendre demain/);
    expect(item(1)).toHaveTextContent(/^Troisième/);
  });

  it("« Plus tard » depuis la feuille : la réponse prend la place du rappel, les autres restent repliés", async () => {
    installFakeApi({
      loggedIn: true,
      reminders: [HOMEWORK, EXAM],
      later: () => ({ returns_at: soon(60), why: null, notify_at: null }),
    });
    renderApp("/today");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^À rendre dans 3 jours/ }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Plus tard" }));
    const list = within(screen.getByRole("list", { name: "Rappels" }));
    expect(await list.findByRole("status")).toHaveTextContent(/^De retour dans Ma journée/);
    expect(list.getAllByRole("listitem")).toHaveLength(1);
    expect(list.getByText("À rendre dans 3 jours")).toBeVisible();
    expect(screen.getByRole("button", { name: "1 autre rappel" })).toBeVisible();
  });

  it("un « Plus tard » perdu laisse la carte et le dit", async () => {
    const state = installFakeApi({ loggedIn: true, reminders: [HOMEWORK] });
    renderApp("/today");
    const user = userEvent.setup();
    const list = within(await screen.findByRole("list", { name: "Rappels" }));
    state.reminders = [];
    await user.click(list.getByRole("button", { name: "Plus tard" }));
    expect(await screen.findByText("Ta réponse n'a pas pu être enregistrée. Réessaie.")).toBeVisible();
    expect(list.getByText(HOMEWORK.body)).toBeVisible();
  });

  it("explique un rappel : règle, faits, décisions, sans modèle de langage", async () => {
    installFakeApi({ loggedIn: true, reminders: [HOMEWORK], reminderWhy: new Map([["r1", WHY]]) });
    renderApp("/today");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^À rendre dans 3 jours/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "À rendre dans 3 jours" }));
    await user.click(dialog.getByRole("button", { name: "Pourquoi ce rappel ?" }));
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
    expect(screen.queryByRole("list", { name: "Rappels" })).toBeNull();
  });
});
