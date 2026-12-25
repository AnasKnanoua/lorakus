/**
 * Les trois endroits (D-Z), Mes choses et Réglages, contre le faux backend : où l'on est, chaque
 * lien ouvre sa page, un module désactivé ne bloque rien, la barre se cache avec le clavier.
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

afterEach(() => {
  vi.unstubAllGlobals();
});

const bar = () => screen.findByRole("navigation", { name: "Aller à" });

function idea(id: string) {
  return { id, text: `Idée ${id}`, status: "inbox" as const, created_at: "2026-11-17T10:00:00Z" };
}

describe("la barre des trois endroits", () => {
  it("montre trois endroits, chacun avec son mot", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    const places = within(await bar());
    expect([...(await bar()).children].map((e) => e.textContent)).toEqual(["Noter", "Quoi faire", "Mes choses"]);
    expect(places.getByRole("link", { name: "Quoi faire" })).toHaveAttribute("href", "/maintenant");
    expect(places.getByRole("link", { name: "Mes choses" })).toHaveAttribute("href", "/mes-choses");
  });

  it.each([
    ["/maintenant", "Quoi faire", "page"],
    ["/today", "Quoi faire", "true"],
    ["/mes-choses", "Mes choses", "page"],
    ["/reglages", "Mes choses", "true"],
    ["/academic", "Mes choses", "true"],
    ["/memoire", "Mes choses", "true"],
  ])("sur %s, dit qu'on est dans %s", async (path, name, current) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    const here = (await bar()).querySelectorAll("[aria-current]");
    expect([...here].map((e) => [e.textContent, e.getAttribute("aria-current")])).toEqual([[name, current]]);
  });

  it.each(["/", "/today"])("sur %s, un seul chemin mène à Quoi faire", async (path) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getAllByRole("link", { name: /Quoi faire/ })).toHaveLength(1);
  });

  it("ne désigne aucun endroit sur l'accueil", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    expect((await bar()).querySelector("[aria-current]")).toBeNull();
  });

  it("rend le focus à « Noter » quand la fenêtre se ferme", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/mes-choses");
    const user = userEvent.setup();
    const note = within(await bar()).getByRole("button", { name: "Noter une idée" });
    await user.click(note);
    await screen.findByRole("dialog", { name: "Noter une idée" });
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(note).toHaveFocus();
    });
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
    renderApp("/mes-choses");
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
  it("compte chaque type et mène à sa page", async () => {
    const api = installFakeApi({ loggedIn: true, revisionEnabled: true });
    api.ideas.push(idea("a"), idea("b"));
    api.revision = { ...api.revision, enabled: true, remind_at: "18:30" };
    renderApp("/mes-choses");

    expect(await screen.findByRole("heading", { level: 1, name: "Mes choses" })).toBeVisible();
    expect(await screen.findByRole("link", { name: "2 Idées" })).toHaveAttribute("href", "/projets");
    expect(await screen.findByRole("link", { name: "18 h 30 Révision" })).toHaveAttribute("href", "/revisions");
    const page = within(screen.getByRole("main"));
    expect(page.getByRole("link", { name: /Projets?$/ })).toHaveAttribute("href", "/projets#en-cours");
    expect(page.getByRole("link", { name: /Devoirs?$/ })).toHaveAttribute("href", "/academic");
  });

  it("accorde le mot quand il n'y en a qu'une", async () => {
    const api = installFakeApi({ loggedIn: true });
    api.ideas.push(idea("a"));
    renderApp("/mes-choses");
    expect(await screen.findByRole("link", { name: "1 Idée" })).toBeVisible();
  });

  it("garde le lien, sans nombre, quand le module est désactivé", async () => {
    installFakeApi({ loggedIn: true, projectsEnabled: false, revisionEnabled: false });
    const { router } = renderApp("/mes-choses");
    const user = userEvent.setup();
    expect(await screen.findByRole("link", { name: "Révision" })).toBeVisible();
    await user.click(screen.getByRole("link", { name: "Idées" }));
    expect(await screen.findByRole("heading", { name: "Active les projets" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/projets");
  });

  it("un rappel de révision éteint n'affiche pas d'heure", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true });
    const { queryClient } = renderApp("/mes-choses");
    await waitFor(() => {
      expect(queryClient.getQueryData(["revision"])).toMatchObject({ enabled: false });
    });
    expect(await screen.findByRole("link", { name: "Révision" })).toBeVisible();
  });
});

describe("réglages", () => {
  it.each([
    ["Notifications", "/notifications"],
    ["Mémoire", "/memoire"],
    ["Calendriers", "/calendriers"],
    ["Mes données", "/donnees"],
  ])("à deux appuis, %s ouvre la page du même nom", async (name, path) => {
    installFakeApi({ loggedIn: true });
    const { router } = renderApp("/");
    const user = userEvent.setup();
    await user.click(within(await bar()).getByRole("link", { name: "Mes choses" }));
    await user.click(await screen.findByRole("link", { name: "Réglages" }));
    await screen.findByRole("heading", { level: 1, name: "Réglages" });
    await user.click(within(screen.getByRole("main")).getByRole("link", { name }));
    expect(await screen.findByRole("heading", { level: 1, name })).toBeVisible();
    expect(router.state.location.pathname).toBe(path);
  });

  it.each(["/mes-choses", "/reglages"])("%s n'a pas de défaut d'accessibilité détectable", async (path) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    await screen.findByRole("heading", { level: 1 });
    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
