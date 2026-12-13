/**
 * Éveil estimé dans Ma journée (PR 60, ADR 0044), contre le faux backend : l'état en clair,
 * « Je vais dormir » et « Je suis debout », rien envoyé sans clic.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

import { PRESENCE_TEXT } from "./Presence";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("éveil", () => {
  it("dit ce que Lorakus croit et passe de réveillé à endormi, puis l'inverse", async () => {
    const state = installFakeApi({ loggedIn: true });
    renderApp("/today");
    const user = userEvent.setup();

    const region = await screen.findByRole("region", { name: "Éveil" });
    expect(region).toHaveTextContent(PRESENCE_TEXT.awake);
    expect(state.requests.some((r) => r.path === "/api/v1/account/presence" && r.method === "PUT")).toBe(false);

    await user.click(within(region).getByRole("button", { name: "Je vais dormir" }));
    await waitFor(() => {
      expect(region).toHaveTextContent(PRESENCE_TEXT.asleep);
    });
    expect(state.presence).toBe("asleep");

    await user.click(within(region).getByRole("button", { name: "Je suis debout" }));
    await waitFor(() => {
      expect(region).toHaveTextContent(PRESENCE_TEXT.awake);
    });
    expect(state.presence).toBe("awake");
    expect(
      state.requests.filter((r) => r.method === "PUT").map((r) => r.body),
    ).toEqual([{ state: "asleep" }, { state: "awake" }]);
  });

  it("sans nouvelles depuis longtemps : le dit, et propose de dormir", async () => {
    installFakeApi({ loggedIn: true, presence: "silent" });
    renderApp("/today");
    const region = await screen.findByRole("region", { name: "Éveil" });
    expect(region).toHaveTextContent("Sans nouvelles de toi depuis plus de 3 heures");
    expect(within(region).getByRole("button", { name: "Je vais dormir" })).toBeInTheDocument();
    const results = await axe.run(region, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
