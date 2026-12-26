/**
 * Page « Révisions », contre le faux backend : activation, lien ouvert sans référent,
 * « Session faite », réglages, refus lisible, accès par le pied de la barre latérale.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { NAV_ITEMS } from "@/navigation";
import { installFakeApi, type FakeRevision } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

// Page chargée à la demande : la charger d'avance, pour ne pas mesurer ce chargement dans les tests.
import { daysText } from "./RevisionScreen";

const LINK = "https://revisions.example/session";

function settings(overrides: Partial<FakeRevision> = {}): FakeRevision {
  return {
    enabled: true,
    remind_at: "18:00",
    days: [1, 2, 3, 4, 5],
    url: LINK,
    done_today: false,
    next_at: "2026-11-23T15:00:00Z",
    ...overrides,
  };
}

describe("révisions", () => {
  it("s'active, puis demande le lien avant de proposer de l'ouvrir", async () => {
    const state = installFakeApi({ loggedIn: true });
    renderApp("/revisions");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Activer" }));

    await user.click(await screen.findByRole("button", { name: "Ajouter le lien" }));
    const link = await screen.findByLabelText("Adresse de la page");
    expect(screen.queryByRole("link", { name: "Ouvrir mes révisions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Session faite" })).toBeNull();
    await user.type(link, LINK);
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("link", { name: "Ouvrir mes révisions" })).toHaveAttribute("href", LINK);
    expect(screen.getByText("Aucun rappel prévu.")).toBeVisible();

    await user.click(screen.getByRole("switch", { name: "Me rappeler ma session" }));
    expect(await screen.findByText(/Prochain rappel : jeudi 26 novembre/)).toBeVisible();
    expect(screen.getByRole("switch", { name: "Me rappeler ma session" })).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Jours tous les jours" }));
    await user.click(await screen.findByRole("button", { name: "dimanche" }));
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("button", { name: "Jours lundi à samedi" })).toBeVisible();
    expect(state.revision).toMatchObject({ enabled: true, remind_at: "18:00", days: [1, 2, 3, 4, 5, 6], url: LINK });
  });

  it("écrit les jours comme on les dit", () => {
    expect(daysText([1, 2, 3, 4, 5, 6, 7])).toBe("tous les jours");
    expect(daysText([1, 2, 3, 4, 5])).toBe("lundi à vendredi");
    expect(daysText([6, 7])).toBe("samedi, dimanche");
    expect(daysText([1, 3, 5])).toBe("lundi, mercredi, vendredi");
  });

  it("change l'heure sans toucher aux autres réglages", async () => {
    const state = installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings() });
    renderApp("/revisions");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Heure 18:00" }));
    const field = await screen.findByLabelText("Heure");
    await user.clear(field);
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeDisabled();
    await user.type(field, "07:30");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("button", { name: "Heure 07:30" })).toBeVisible();
    expect(state.revision).toMatchObject({ enabled: true, remind_at: "07:30", days: [1, 2, 3, 4, 5], url: LINK });
  });

  it("ouvre la page dans un nouvel onglet, sans référent, et reste accessible", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings() });
    renderApp("/revisions");
    const link = await screen.findByRole("link", { name: "Ouvrir mes révisions" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
    const results = await axe.run(document.body);
    expect(results.violations).toEqual([]);
  });

  it("n'affiche jamais un lien qui n'est pas en https", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings({ url: "javascript:alert(1)" }) });
    renderApp("/revisions");
    await screen.findByRole("button", { name: "Session faite" });
    expect(screen.queryByRole("link", { name: "Ouvrir mes révisions" })).toBeNull();
  });

  it("« Session faite » note la session du jour, une fois", async () => {
    const state = installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings() });
    renderApp("/revisions");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Session faite" }));
    expect(await screen.findByText(/Session faite aujourd'hui/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Session faite" })).toBeNull();
    expect(state.requests.filter((r) => r.path === "/api/v1/revision/done")).toHaveLength(1);
  });

  it("montre le refus du serveur et garde la saisie", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings() });
    renderApp("/revisions");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Lien de ta page" }));
    const link = await screen.findByLabelText("Adresse de la page");
    await user.clear(link);
    await user.type(link, "http://revisions.example");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("https://");
    expect(link).toHaveValue("http://revisions.example");
  });

  it("refuse d'enregistrer sans aucun jour", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings({ days: [1] }) });
    renderApp("/revisions");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Jours lundi" }));
    await user.click(await screen.findByRole("button", { name: "lundi" }));
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeDisabled();
  });

  it("s'atteint par le pied de la barre latérale, sans entrée dans la navigation", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings() });
    renderApp("/");
    const nav = within(await screen.findByRole("navigation", { name: "Navigation principale" }));
    await userEvent.setup().click(nav.getByRole("link", { name: "Révisions" }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 1, name: "Révisions" })).toBeVisible();
    });
    expect(NAV_ITEMS.map((item) => item.to as string)).not.toContain("/revisions");
  });
});
