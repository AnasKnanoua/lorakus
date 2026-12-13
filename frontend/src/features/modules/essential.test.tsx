/**
 * Bandeau des modules indispensables (PR 59), contre le faux backend : visible sur toutes les
 * pages tant que le Sergent est desactive, activation en un clic, echec dit sans rien cacher.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { modulesQuery } from "@/lib/queries";
import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

const BANNER = { name: "Sergent désactivé" };

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("modules indispensables", () => {
  it("rien quand le Sergent est actif", async () => {
    installFakeApi({ loggedIn: true });
    const { queryClient } = renderApp("/");
    // Etat des modules recu (pas seulement demande) avant de conclure qu'il n'y a rien.
    await waitFor(() => {
      expect(queryClient.getQueryData(modulesQuery.queryKey)).toBeDefined();
    });
    expect(screen.queryByRole("alert", BANNER)).not.toBeInTheDocument();
  });

  it.each(["/", "/today", "/projets", "/academic", "/calendriers"])(
    "avertit sur %s et active le Sergent en un clic",
    async (path) => {
      const state = installFakeApi({ loggedIn: true, focusEnabled: false });
      renderApp(path);
      const user = userEvent.setup();

      const banner = await screen.findByRole("alert", BANNER);
      expect(banner).toHaveTextContent("Sergent : module désactivé.");
      expect(banner).toHaveTextContent("aucun rappel");
      // Aucun changement sans clic.
      expect(state.requests.some((r) => r.method === "PUT")).toBe(false);

      await user.click(within(banner).getByRole("button", { name: "Activer" }));
      await waitFor(() => {
        expect(screen.queryByRole("alert", BANNER)).not.toBeInTheDocument();
      });
      expect(state.focusEnabled).toBe(true);
      expect(
        state.requests.filter((r) => r.method === "PUT").map((r) => r.path),
      ).toEqual(["/api/v1/modules/focus"]);
    },
  );

  it("avertit aussi sur l'ecran d'activation de l'assistant", async () => {
    // Vu sur la pile de test : l'ecran d'activation remplacait toute la page, bandeau compris.
    installFakeApi({ loggedIn: true, focusEnabled: false, assistantEnabled: false });
    renderApp("/");
    expect(await screen.findByRole("alert", BANNER)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Activer l'assistant" })).toBeInTheDocument();
  });

  it("dit l'echec et garde le bandeau", async () => {
    const state = installFakeApi({ loggedIn: true, focusEnabled: false, focusEnableStatus: 409 });
    renderApp("/");
    const user = userEvent.setup();

    const banner = await screen.findByRole("alert", BANNER);
    await user.click(within(banner).getByRole("button", { name: "Activer" }));
    await waitFor(() => {
      expect(banner).toHaveTextContent("L'activation a échoué, réessaie.");
    });
    expect(state.focusEnabled).toBe(false);
    expect(screen.getByRole("alert", BANNER)).toBeInTheDocument();
  });

  it("n'a aucune faute d'accessibilite", async () => {
    installFakeApi({ loggedIn: true, focusEnabled: false });
    renderApp("/");
    const banner = await screen.findByRole("alert", BANNER);
    const results = await axe.run(banner, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
