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
import "./RevisionScreen";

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

    const link = await screen.findByLabelText("Lien de ta page de révision");
    expect(screen.queryByRole("link", { name: "Ouvrir mes révisions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Session faite" })).toBeNull();
    expect(screen.getByText(/Aucun rappel prévu/)).toBeVisible();

    await user.type(link, LINK);
    await user.click(screen.getByLabelText("Me rappeler ma session"));
    await user.click(screen.getByRole("button", { name: "Dimanche" }));
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));

    expect(await screen.findByRole("link", { name: "Ouvrir mes révisions" })).toHaveAttribute("href", LINK);
    expect(state.revision).toMatchObject({ enabled: true, remind_at: "18:00", days: [1, 2, 3, 4, 5, 6], url: LINK });
    expect(screen.getByText(/Prochain rappel : jeudi 26 novembre/)).toBeVisible();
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
    const link = await screen.findByLabelText("Lien de ta page de révision");
    await user.clear(link);
    await user.type(link, "http://revisions.example");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("https://");
    expect(link).toHaveValue("http://revisions.example");
  });

  it("refuse d'enregistrer sans aucun jour", async () => {
    installFakeApi({ loggedIn: true, revisionEnabled: true, revision: settings({ days: [1] }) });
    renderApp("/revisions");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Lundi" }));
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
