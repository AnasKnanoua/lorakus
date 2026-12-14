/**
 * Bouton « Noter une idée » (PR 62), contre le faux backend : présent sur chaque page (même
 * quand l'assistant est désactivé), Entrée note, refus lisibles sans perdre le texte, boîte à
 * idées rafraîchie, place au-dessus du champ d'une conversation, accessibilité.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

const CLEARANCE = "--composer-clearance";

async function openCapture() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Noter une idée" }));
  const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });
  return { user, dialog, field: within(dialog).getByLabelText("Ton idée") };
}

describe("noter une idée", () => {
  it.each(["/", "/today", "/memoire", "/projets", "/donnees"])("le bouton est visible sur %s", async (path) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    expect(await screen.findByRole("button", { name: "Noter une idée" })).toBeVisible();
  });

  it("note l'idée avec Entrée, ferme la fenêtre et le dit", async () => {
    const api = installFakeApi({ loggedIn: true });
    renderApp("/today");
    const { user, field } = await openCapture();

    expect(field).toHaveFocus();
    await user.type(field, "Une appli pour réviser{Enter}");

    expect(await screen.findByRole("status")).toHaveTextContent("Idée notée");
    expect(api.captures).toEqual(["Une appli pour réviser"]);
    expect(api.ideas.map((i) => i.text)).toEqual(["Une appli pour réviser"]);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });

  it("rafraîchit la boîte à idées affichée", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/projets");
    await screen.findByRole("heading", { level: 1, name: "Projets" });
    const { user, field } = await openCapture();

    await user.type(field, "Un widget pour Ma journée");
    await user.click(screen.getByRole("button", { name: "Noter" }));

    expect(await screen.findByText("Un widget pour Ma journée")).toBeVisible();
  });

  it("montre le refus du serveur et garde le texte", async () => {
    const api = installFakeApi({ loggedIn: true });
    api.ideas.push({ id: "i1", text: "Même idée", status: "inbox", created_at: "2026-11-17T10:00:00Z" });
    renderApp("/today");
    const { user, dialog, field } = await openCapture();

    await user.type(field, "même idée{Enter}");

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Cette idée est déjà dans ta boîte.");
    expect(field).toHaveValue("même idée");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByRole("status")).toBeNull();
    expect(api.ideas).toHaveLength(1);
  });

  it("dit que la boîte est désactivée sans rien noter", async () => {
    const api = installFakeApi({ loggedIn: true, projectsEnabled: false });
    renderApp("/today");
    const { user, dialog, field } = await openCapture();

    await user.type(field, "Une idée{Enter}");

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("La boîte à idées est désactivée");
    expect(api.ideas).toEqual([]);
  });

  it("n'envoie rien tant que le champ est vide", async () => {
    const api = installFakeApi({ loggedIn: true });
    renderApp("/today");
    const { user, dialog, field } = await openCapture();

    expect(within(dialog).getByRole("button", { name: "Noter" })).toBeDisabled();
    await user.type(field, "   {Enter}");

    expect(api.captures).toEqual([]);
    expect(screen.getByRole("dialog")).toBeVisible();
  });

  it("annuler garde la page telle quelle", async () => {
    const api = installFakeApi({ loggedIn: true });
    renderApp("/today");
    const { user, dialog, field } = await openCapture();

    await user.type(field, "Pas maintenant");
    await user.click(within(dialog).getByRole("button", { name: "Annuler" }));

    expect(api.captures).toEqual([]);
    expect(screen.getByRole("button", { name: "Noter une idée" })).toHaveFocus();
  });

  it("reste disponible quand l'assistant est désactivé", async () => {
    const api = installFakeApi({ loggedIn: true, assistantEnabled: false });
    renderApp("/");
    const { user, field } = await openCapture();

    await user.type(field, "Idée sans assistant{Enter}");

    expect(await screen.findByRole("status")).toHaveTextContent("Idée notée");
    expect(api.captures).toEqual(["Idée sans assistant"]);
  });

  it("se pose au-dessus du champ de la conversation, puis revient en bas de la page", async () => {
    installFakeApi({
      loggedIn: true,
      conversations: new Map([["c1", { id: "c1", title: "Sujet", messages: [] }]]),
    });
    const { router } = renderApp("/c/c1");
    await screen.findByRole("textbox", { name: "Message à Lorakus" });

    await waitFor(() => {
      expect(document.documentElement.style.getPropertyValue(CLEARANCE)).toMatch(/^\d+px$/);
    });
    const holder = screen.getByRole("button", { name: "Noter une idée" }).parentElement;
    expect(holder?.style.bottom).toContain(`var(${CLEARANCE}, 0px)`);

    await router.navigate({ to: "/today" });
    await waitFor(() => {
      expect(document.documentElement.style.getPropertyValue(CLEARANCE)).toBe("");
    });
  });

  it("n'a pas de défaut d'accessibilité détectable, fenêtre ouverte", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/today");
    await openCapture();

    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
