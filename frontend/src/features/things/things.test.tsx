/**
 * La navigation de Listes (D-AC), contre le faux backend : la barre à quatre mots, Mes choses,
 * le résumé du matin, Discuter, Réglages, le retour, et la barre qui se cache avec le clavier.
 */
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

afterEach(() => {
  vi.unstubAllGlobals();
});

const bar = () => screen.findByRole("navigation", { name: "Aller à" });
/** Un lien de la page, pas de la barre laterale (jsdom affiche les deux). */
const link = async (name: string | RegExp) => within(await screen.findByRole("main")).findByRole("link", { name });

function idea(id: string) {
  return { id, text: `Idée ${id}`, status: "inbox" as const, created_at: "2026-11-17T10:00:00Z" };
}

const REPORT = {
  id: "t1",
  title: "Compte rendu TP 3",
  part_of: null,
  reason: "En retard : c'était à rendre hier.",
  overdue: true,
  estimate_minutes: 90,
  open_steps: 0,
  signal_id: null as string | null,
  starts_at: null as string | null,
  planned: null as string | null,
};

describe("la barre à quatre mots", () => {
  it.each(["/academic", "/projets", "/idees"])("sur %s, un seul retour, à côté du titre", async (path) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    expect(await screen.findAllByRole("link", { name: "Retour à Mes choses" })).toHaveLength(1);
  });

  it("montre quatre endroits, chacun avec son mot et sa page", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    const places = within(await bar()).getAllByRole("link");
    expect(places.map((e) => [e.textContent, e.getAttribute("href")])).toEqual([
      ["Ma journée", "/today"],
      ["Quoi faire", "/maintenant"],
      ["Mes choses", "/"],
      ["Discuter", "/nouvelle"],
    ]);
  });

  it.each([
    ["/", "Mes choses", "page"],
    ["/today", "Ma journée", "page"],
    ["/maintenant", "Quoi faire", "page"],
    ["/nouvelle", "Discuter", "page"],
    ["/discussions", "Discuter", "true"],
    ["/reglages", "Mes choses", "true"],
    ["/academic", "Mes choses", "true"],
    ["/idees", "Mes choses", "true"],
    ["/projets/p1", "Mes choses", "true"],
    ["/memoire", "Mes choses", "true"],
  ])("sur %s, dit qu'on est dans %s", async (path, name, current) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    const here = (await bar()).querySelectorAll("[aria-current]");
    expect([...here].map((e) => [e.textContent, e.getAttribute("aria-current")])).toEqual([[name, current]]);
  });

  it("s'efface dans une conversation, où le retour mène aux conversations", async () => {
    installFakeApi({
      loggedIn: true,
      conversations: new Map([["c1", { id: "c1", title: "Sujet", messages: [] }]]),
    });
    const { router } = renderApp("/c/c1");
    const user = userEvent.setup();
    const back = await screen.findByRole("link", { name: "Retour à Conversations" });
    expect(await bar()).toHaveClass("hidden");
    await user.click(back);
    expect(await screen.findByRole("heading", { level: 1, name: "Conversations" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/discussions");
    expect(await bar()).not.toHaveClass("hidden");
  });

  it("se cache avec le clavier du téléphone, et revient quand il se ferme", async () => {
    const viewport = Object.assign(new EventTarget(), { height: 800, scale: 1 });
    vi.stubGlobal("visualViewport", viewport);
    vi.stubGlobal("matchMedia", (media: string) => ({
      matches: media === "(pointer: coarse)",
      media,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    const resize = (height: number, scale = 1) => {
      act(() => {
        Object.assign(viewport, { height, scale });
        viewport.dispatchEvent(new Event("resize"));
      });
    };
    installFakeApi({ loggedIn: true });
    renderApp("/");
    const places = await bar();

    resize(740); // la barre d'adresse du navigateur apparaît
    expect(places).not.toHaveClass("hidden");
    resize(480);
    expect(places).toHaveClass("hidden");
    resize(800);
    expect(places).not.toHaveClass("hidden");
    resize(400, 2); // zoom avec deux doigts
    expect(places).not.toHaveClass("hidden");
  });
});

describe("mes choses", () => {
  it("dit l'état de chaque sorte de chose et mène à sa page", async () => {
    const api = installFakeApi({ loggedIn: true, revisionEnabled: true });
    api.ideas.push(idea("a"), idea("b"));
    api.revision = { ...api.revision, url: "https://example.com/r", done_today: true };
    renderApp("/");

    expect(await link("Idées 2 notées")).toHaveAttribute("href", "/idees");
    expect(await link("Révisions faites")).toHaveAttribute("href", "/revisions");
    expect(await link(/^Projets /)).toHaveAttribute("href", "/projets");
    expect(await link(/^Cours /)).toHaveAttribute("href", "/academic");
    expect(await link("Calendriers")).toHaveAttribute("href", "/calendriers");
  });

  it("accorde le mot quand il n'y a qu'une idée, et dit que les révisions sont à régler", async () => {
    const api = installFakeApi({ loggedIn: true, revisionEnabled: true });
    api.ideas.push(idea("a"));
    renderApp("/");
    expect(await link("Idées 1 notée")).toBeVisible();
    expect(await link("Révisions à régler")).toBeVisible();
  });

  it("garde le lien d'un module désactivé, et le dit", async () => {
    installFakeApi({ loggedIn: true, projectsEnabled: false, revisionEnabled: false });
    const { router } = renderApp("/");
    const user = userEvent.setup();
    expect(await link("Révisions à activer")).toBeVisible();
    await user.click(await link("Idées à activer"));
    expect(await screen.findByRole("heading", { name: "Active les projets" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/idees");
  });

  it("commence la première chose à faire et fait taire son rappel", async () => {
    const api = installFakeApi({ loggedIn: true, next: [{ ...REPORT, signal_id: "s1" }] });
    renderApp("/");
    const user = userEvent.setup();
    const first = within(await screen.findByRole("region", { name: "Compte rendu TP 3" }));
    expect(first.getByText("À faire en premier")).toBeVisible();
    expect(first.getByText(REPORT.reason)).toHaveClass("text-danger");
    expect(first.getByText(/Environ 1 h 30\./)).toBeVisible();

    await user.click(first.getByRole("button", { name: "Je commence" }));

    expect(await first.findByRole("status")).toHaveTextContent(
      "Plus de notification pour ce rappel. Tu peux fermer Lorakus.",
    );
    expect(first.queryByRole("button")).toBeNull();
    expect(api.requests.filter((r) => r.method === "POST").map((r) => r.path)).toEqual([
      "/api/v1/notifications/cards/s1/started",
    ]);
  });

  it("dit l'heure prévue à la place, quand ce n'est pas pour maintenant", async () => {
    const planned = "Prévu à 15 h 45, après « Machine Learning ».";
    installFakeApi({ loggedIn: true, next: [{ ...REPORT, starts_at: "2026-11-18T12:45:00Z", planned }] });
    renderApp("/");
    const first = within(await screen.findByRole("region", { name: "Compte rendu TP 3" }));
    expect(first.getByText("Prévu à 15 h 45, après « Machine Learning »")).toBeVisible();
    expect(first.queryByText("À faire en premier")).toBeNull();
  });

  it("commencer sans rappel le dit au serveur ; une panne se dit et se réessaie", async () => {
    const api = installFakeApi({ loggedIn: true, next: [REPORT] });
    renderApp("/");
    const user = userEvent.setup();
    const start = await screen.findByRole("button", { name: "Je commence" });
    api.next = null;
    await user.click(start);
    expect(await screen.findByRole("alert")).toHaveTextContent("Ça n'a pas marché. Réessaie.");
    api.next = [REPORT];
    await user.click(screen.getByRole("button", { name: "Je commence" }));
    expect(await screen.findByText("C'est parti")).toBeVisible();
    expect(api.requests.filter((r) => r.method === "POST").map((r) => r.path)).toEqual([
      `/api/v1/planning/tasks/${REPORT.id}/started`,
    ]);
  });

  it("garde la même place en attendant, sans rien à faire et après une panne, et réessaie", async () => {
    const api = installFakeApi({ loggedIn: true, next: [REPORT] });
    const answer = globalThis.fetch;
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
      if (input instanceof Request && input.url.endsWith("/planning/next")) await held;
      return answer(input);
    });
    renderApp("/");
    const waiting = await screen.findByRole("region", { name: "À faire en premier" });
    expect(waiting).toHaveAttribute("aria-busy", "true");
    const place = waiting.className;
    expect(place).toMatch(/(^| )h-\d+/); // une hauteur fixe, pas celle du contenu
    release();
    expect(await screen.findByRole("region", { name: REPORT.title })).toHaveClass(place, { exact: true });

    cleanup();
    api.next = [];
    renderApp("/");
    const none = await screen.findByText("Rien à faire pour l'instant.");
    expect(none.closest("section")).toHaveClass(place, { exact: true });

    cleanup();
    api.next = null;
    renderApp("/");
    // l'application réessaie deux fois avant de le dire
    const failed = await screen.findByRole("alert", {}, { timeout: 8000 });
    expect(failed).toHaveTextContent("Ta première chose à faire n'a pas pu être lue.");
    expect(failed.closest("section")).toHaveClass(place, { exact: true });
    api.next = [REPORT];
    await userEvent.setup().click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("region", { name: REPORT.title })).toBeVisible();
  }, 15_000);
});

describe("résumé du matin", () => {
  const SUMMARY = {
    id: "b1",
    module: "focus",
    kind: "briefing",
    day: "2026-11-19",
    title: "Jeudi 19 novembre 2026",
    prepared_at: "2026-11-18T15:15:00Z",
    sections: [{ heading: "Agenda", lines: ["08:40 - 10:30 · CSEC 507 · A-101"] }],
  };

  it("a toujours sa ligne ; lu, elle dit qu'il n'y a rien à lire", async () => {
    const api = installFakeApi({ loggedIn: true, preparations: [SUMMARY] });
    const { router } = renderApp("/");
    const user = userEvent.setup();
    await user.click(await link("Résumé du matin jeudi"));
    expect(await screen.findByRole("heading", { level: 1, name: "Résumé du matin" })).toBeVisible();
    expect(screen.getByText("Jeudi 19 novembre 2026")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Agenda" })).getByText(/CSEC 507/)).toBeVisible();
    expect(api.preparations).toHaveLength(1); // ouvrir n'est pas lire

    await user.click(screen.getByRole("button", { name: "J'ai lu" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Mes choses" })).toBeVisible();
    expect(await link("Résumé du matin rien à lire")).toBeVisible();
    expect(api.preparations).toEqual([]);
    expect(router.state.location.pathname).toBe("/");
  });

  it("sans résumé, la ligne et la page le disent", async () => {
    installFakeApi({ loggedIn: true });
    const { router } = renderApp("/");
    await userEvent.setup().click(await link("Résumé du matin rien à lire"));
    expect(router.state.location.pathname).toBe("/resume");
    expect(await screen.findByText("Rien à lire pour l'instant.")).toBeVisible();
  });
});

describe("discuter", () => {
  it("s'ouvre prêt à écrire ; une ancienne conversation est à un appui de là", async () => {
    installFakeApi({
      loggedIn: true,
      conversations: new Map([["c1", { id: "c1", title: "réviser les stats", messages: [] }]]),
    });
    const { router } = renderApp("/");
    const user = userEvent.setup();
    await user.click(within(await bar()).getByRole("link", { name: "Discuter" }));
    expect(await screen.findByLabelText("Message à Lorakus")).toBeVisible();
    expect(screen.getByRole("button", { name: "Organise ma journée" })).toBeVisible();
    expect(await bar()).not.toHaveClass("hidden");

    await user.click(await link("Conversations"));
    await user.click(await link("Réviser les stats"));
    expect(router.state.location.pathname).toBe("/c/c1");
    // Au bout du fil, pas dans la barre du haut : près du pouce.
    const fresh = await link("Nouvelle conversation");
    expect(fresh.closest("header")).toBeNull();
    await user.click(fresh);
    expect(await screen.findByLabelText("Message à Lorakus")).toBeVisible();
    expect(router.state.location.pathname).toBe("/nouvelle");
  });

  it("au doigt, le clavier attend qu'on touche le champ", async () => {
    vi.stubGlobal("matchMedia", (media: string) => ({
      matches: media === "(pointer: coarse)",
      media,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    installFakeApi({ loggedIn: true });
    renderApp("/nouvelle");
    expect(await screen.findByLabelText("Message à Lorakus")).not.toHaveFocus();
  });

  it("affiche 25 conversations, puis les suivantes sur demande", async () => {
    installFakeApi({
      loggedIn: true,
      conversations: new Map(
        Array.from({ length: 30 }, (_, i) => [`c${String(i)}`, { id: `c${String(i)}`, title: `Sujet ${String(i)}`, messages: [] }]),
      ),
    });
    renderApp("/discussions");
    const page = within(await screen.findByRole("main"));
    await page.findByRole("link", { name: "Sujet 29" });
    expect(page.queryByRole("link", { name: "Sujet 4" })).toBeNull();
    await userEvent.setup().click(page.getByRole("button", { name: "Afficher plus (5)" }));
    expect(page.getByRole("link", { name: "Sujet 4" })).toBeVisible();
  });
});

describe("réglages", () => {
  it.each([
    ["Notifications", "/notifications"],
    ["Mémoire", "/memoire"],
    ["Mes données", "/donnees"],
  ])("à deux appuis, %s ouvre la page du même nom, et le retour revient", async (name, path) => {
    installFakeApi({ loggedIn: true });
    const { router } = renderApp("/");
    const user = userEvent.setup();
    await user.click(await link("Réglages mémoire, notifications, données"));
    await screen.findByRole("heading", { level: 1, name: "Réglages" });
    await user.click(await link(new RegExp(`^${name}`)));
    expect(await screen.findByRole("heading", { level: 1, name })).toBeVisible();
    expect(router.state.location.pathname).toBe(path);
    await user.click(screen.getByRole("link", { name: "Retour à Réglages" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Réglages" })).toBeVisible();
  });

  it("se déconnecter ramène à la connexion", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/reglages");
    const page = within(await screen.findByRole("main"));
    await userEvent.setup().click(await page.findByRole("button", { name: "Se déconnecter" }));
    expect(await screen.findByLabelText("Adresse e-mail")).toBeVisible();
  });
});

it.each(["/", "/nouvelle", "/discussions", "/reglages", "/resume"])("%s n'a pas de défaut d'accessibilité détectable", async (path) => {
  installFakeApi({ loggedIn: true, next: [REPORT] });
  renderApp(path);
  await screen.findByRole("heading", { level: 1 });
  await waitFor(() => {
    expect(screen.queryByText("Chargement…")).toBeNull();
  });
  const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
});
