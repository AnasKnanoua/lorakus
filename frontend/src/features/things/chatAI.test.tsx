/** « Qui répond » dans Réglages : la coche ne va qu'à celui qui répond vraiment (ADR 0047). */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ChatAI } from "@/api/account";
import { untilTime } from "@/lib/format";
import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

afterEach(() => {
  vi.unstubAllGlobals();
});

const WORKS: ChatAI = {
  choice: "my_claude",
  answering: "my_claude",
  my_claude: "connected",
  limited_until: null,
  api_key: "ready",
};
const FALLBACK = { ...WORKS, answering: "api_key" } as const;

async function rows() {
  const list = await screen.findByRole("list", { name: "Qui répond" });
  return within(list).getAllByRole("button");
}

async function open(chatAI?: ChatAI) {
  const state = installFakeApi({ loggedIn: true, ...(chatAI && { chatAI }) });
  renderApp("/reglages");
  await waitFor(async () => {
    expect((await rows())[1]).not.toHaveTextContent(/^Clé API\s*$/);
  });
  return { state, user: userEvent.setup() };
}

/** Ce que dit chaque ligne, et si elle est cochée. */
async function shown() {
  return (await rows()).map((row) => [row.textContent, row.getAttribute("aria-pressed") === "true"]);
}

describe("qui répond dans le chat", () => {
  it.each<[string, ChatAI, [string, boolean], [string, boolean]]>([
    ["connecté", WORKS, ["Mon Claude connecté", true], ["Clé API payée à l'usage", false]],
    [
      "jamais essayé",
      { ...WORKS, my_claude: "untried" },
      ["Mon Claude pas encore essayé", true],
      ["Clé API payée à l'usage", false],
    ],
    [
      "limite",
      { ...FALLBACK, my_claude: "limited" },
      ["Mon Claude limite atteinte", false],
      ["Clé API répond en attendant", true],
    ],
    [
      "jeton refusé",
      { ...FALLBACK, my_claude: "reconnect" },
      ["Mon Claude à reconnecter", false],
      ["Clé API répond en attendant", true],
    ],
    [
      "panne",
      { ...FALLBACK, my_claude: "down" },
      ["Mon Claude n'a pas répondu au dernier message", false],
      ["Clé API répond en attendant", true],
    ],
    [
      "pas installé",
      { ...FALLBACK, my_claude: "absent" },
      ["Mon Claude pas encore installé", false],
      ["Clé API payée à l'usage", true],
    ],
    [
      "les deux épuisés",
      { ...WORKS, answering: null, my_claude: "limited", api_key: "capped" },
      ["Mon Claude limite atteinte", false],
      ["Clé API plafond du mois atteint", false],
    ],
    [
      "coupure générale",
      { ...WORKS, answering: null, my_claude: "paused", api_key: "paused" },
      ["Mon Claude en pause", false],
      ["Clé API en pause", false],
    ],
  ])("%s", async (_, state, mine, key) => {
    await open(state);
    expect(await shown()).toEqual([mine, key]);
  });

  it("dit jusqu'à quelle heure", async () => {
    const back = new Date(Date.now() + 3 * 86_400_000).toISOString();
    await open({ ...FALLBACK, my_claude: "limited", limited_until: back });
    expect((await rows())[0]).toHaveTextContent(/limite atteinte jusqu'au \d+(er)? \S+, \d+ h/);
  });

  it("change d'un appui, et garde le choix", async () => {
    const { state, user } = await open(WORKS);
    await user.click(screen.getByRole("button", { name: /^Clé API/ }));
    await waitFor(async () => {
      expect(await shown()).toEqual([
        ["Mon Claude connecté", false],
        ["Clé API payée à l'usage", true],
      ]);
    });
    expect(state.chatAI.choice).toBe("api_key");
    await user.click(screen.getByRole("button", { name: /^Mon Claude/ }));
    await waitFor(async () => {
      expect((await shown())[0]?.[1]).toBe(true);
    });
  });

  it("ne laisse pas choisir ce qui n'est pas installé", async () => {
    await open();
    const [mine, key] = await rows();
    expect(mine).toBeDisabled();
    expect(key).toBeEnabled();
  });

  it("dit que le choix n'a pas été enregistré, et ne le montre pas", async () => {
    const { state, user } = await open(WORKS);
    state.chatAIFail = true;
    await user.click(screen.getByRole("button", { name: /^Clé API/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ton choix n'a pas pu être enregistré. Réessaie.");
    expect((await shown()).map(([, active]) => active)).toEqual([true, false]);
  });

  it("n'a pas de défaut d'accessibilité détectable", async () => {
    await open(WORKS);
    const results = await axe.run(await screen.findByRole("main"), { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations).toEqual([]);
  });
});

describe("untilTime", () => {
  const now = new Date("2026-11-20T12:00:00Z");
  it.each([
    ["2026-11-20T13:30:00Z", "jusqu'à 14 h 30"],
    ["2026-11-20T14:00:00Z", "jusqu'à 15 h"],
    ["2026-11-20T23:05:00Z", "jusqu'à demain, 0 h 05"],
    ["2026-11-27T08:00:00Z", "jusqu'au 27 nov., 9 h"],
  ])("%s", (iso, text) => {
    expect(untilTime(iso, "Europe/Paris", now)).toBe(text);
  });
});
