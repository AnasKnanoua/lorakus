/** « À confirmer » dans Ma journée (D-AR) : ce qui est dicté attend sept jours, rien n'est coché d'avance. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import type { WaitingLine } from "@/api/tools";
import { emptyToday, installFakeApi, type FakeAction, type FakeState } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

const DECIDE = "/api/v1/tools/confirmations/decide";

function line(id: string, overrides: Partial<WaitingLine> = {}): WaitingLine {
  return {
    confirmation_id: id,
    tool: "academic.add_assessment",
    label: `Maths : ${id}`,
    summary: `Ajouter un devoir : « ${id} »`,
    created_at: "2026-11-17T09:00:00Z", // un mardi ; aujourd'hui est mercredi 18
    expires_at: "2026-11-24T09:00:00Z",
    origin: "conversation:11111111-1111-4111-8111-111111111111",
    problem: null,
    retimable: false,
    ...overrides,
  };
}

async function open(lines: WaitingLine[], more = 0, state: Partial<FakeState> = {}) {
  const api = installFakeApi({ loggedIn: true, today: emptyToday(), waiting: { lines, more }, ...state });
  renderApp("/today");
  const user = userEvent.setup();
  const total = lines.length + more;
  await user.click(await screen.findByRole("button", { name: `${String(total)} ${total > 1 ? "choses" : "chose"} à confirmer` }));
  return { api, user, sheet: await screen.findByRole("dialog", { name: "À confirmer" }) };
}

const sent = (api: FakeState) => api.requests.filter((r) => r.path.startsWith("/api/v1/tools/") && r.method === "POST").map((r) => [r.path, r.body]);

describe("à confirmer", () => {
  it("rien en attente : aucune ligne dans Ma journée", async () => {
    installFakeApi({ loggedIn: true, today: emptyToday() });
    renderApp("/today");
    await screen.findByRole("button", { name: "Organiser" });
    expect(screen.queryByText(/à confirmer/)).toBeNull();
  });

  it("une liste illisible se dit : rien à l'écran ferait croire que tout est noté", async () => {
    installFakeApi({ loggedIn: true, today: emptyToday(), waitingFails: true });
    renderApp("/today");
    expect(await screen.findByText(/Je n'arrive pas à lire ce qui attend ta confirmation/, {}, { timeout: 4000 })).toBeVisible();
  });

  it("rien n'est coché d'avance, et rien ne part sans une ligne cochée", async () => {
    const { api, sheet } = await open([line("DM 3"), line("TP 4", { created_at: "2026-11-14T09:00:00Z" })]);
    const boxes = within(sheet).getAllByRole("checkbox");
    expect(boxes).toHaveLength(2);
    for (const box of boxes) expect(box).not.toBeChecked();
    expect(within(sheet).getByRole("button", { name: "Noter" })).toBeDisabled();
    expect(within(sheet).getByRole("button", { name: "Refuser" })).toBeDisabled();
    expect(boxes[0]).toHaveTextContent("Proposé hier");
    expect(boxes[1]).toHaveTextContent("Proposé samedi");
    expect(sent(api)).toEqual([]);
    expect((await axe.run(sheet)).violations).toEqual([]);
  });

  it("note seulement ce qui est coché ; le reste attend encore", async () => {
    const { api, user, sheet } = await open([line("DM 3"), line("TP 4")]);
    await user.click(within(sheet).getByRole("checkbox", { name: /DM 3/ }));
    await user.click(within(sheet).getByRole("button", { name: "Noter (1)" }));
    expect(await within(sheet).findByText("Noté")).toBeVisible();
    expect(sent(api)).toEqual([[DECIDE, { confirm: ["DM 3"], refuse: [] }]]);
    expect(within(sheet).getByRole("checkbox", { name: /TP 4/ })).not.toBeChecked();
    // Une ligne décidée garde sa place, même dictée à la même seconde que sa voisine.
    expect(within(sheet).getAllByRole("listitem")[0]).toHaveTextContent("DM 3");
  });

  it("refuser dit que rien n'est noté, puis la ligne disparaît de Ma journée", async () => {
    const { api, user, sheet } = await open([line("DM 3")]);
    await user.click(within(sheet).getByRole("checkbox"));
    await user.click(within(sheet).getByRole("button", { name: "Refuser" }));
    expect(await within(sheet).findByText("Refusé : rien n'est noté")).toBeVisible();
    expect(sent(api)).toEqual([[DECIDE, { confirm: [], refuse: ["DM 3"] }]]);
    await user.click(await within(sheet).findByRole("button", { name: "OK" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(screen.queryByText(/à confirmer/)).toBeNull();
  });

  it("une ligne en échec reste, avec sa raison", async () => {
    const { user, sheet } = await open([line("DM 3")], 0, { failingCards: new Map([["DM 3", "Ce devoir est déjà noté."]]) });
    await user.click(within(sheet).getByRole("checkbox"));
    await user.click(within(sheet).getByRole("button", { name: "Noter (1)" }));
    expect(await within(sheet).findByText("Ce devoir est déjà noté.")).toBeVisible();
    expect(within(sheet).getByRole("checkbox")).toBeVisible();
  });

  it("une ligne remplacée entre-temps dit qu'elle n'est pas notée, au lieu de disparaître", async () => {
    const card: FakeAction = { kind: "card", tool: "x", groupable: true, status: "replaced" };
    const { user, sheet } = await open([line("DM 3")], 0, { cards: new Map([["DM 3", card]]) });
    await user.click(within(sheet).getByRole("checkbox"));
    await user.click(within(sheet).getByRole("button", { name: "Noter (1)" }));
    expect(await within(sheet).findByText("Pas noté : remplacé par une carte plus récente")).toBeVisible();
    expect(within(sheet).queryByText("Noté")).toBeNull();
  });

  it("le nombre annoncé est celui des lignes de la liste, même celles qu'on ne peut plus noter", async () => {
    const past = line("r1", { problem: "Cette heure est déjà passée.", retimable: true });
    const { sheet } = await open([line("DM 3"), line("TP 4", { problem: "Déjà noté." }), past]);
    expect(screen.getByText("3 choses à confirmer")).toBeInTheDocument();
    expect(within(sheet).getAllByRole("listitem")).toHaveLength(3);
  });

  it("montre tout le texte de la carte : quoi, puis les précisions", async () => {
    const { sheet } = await open([line("DM 3", { summary: "Ajouter un devoir : « DM 3 »\nCours : Maths\nDurée estimée : 2 h" })]);
    expect(within(sheet).getByText("Ajouter un devoir : « DM 3 »")).toHaveClass("font-semibold");
    expect(within(sheet).getByRole("checkbox", { name: /« DM 3 »\s+Cours : Maths\s+Durée estimée : 2 h\s+Proposé hier/ })).toBeVisible();
  });

  it("une ligne impossible n'a pas de case : sa raison, et la retirer", async () => {
    const { api, user, sheet } = await open([line("DM 3", { problem: "Ce devoir est déjà noté." })]);
    expect(within(sheet).queryByRole("checkbox")).toBeNull();
    expect(within(sheet).getByText("Ce devoir est déjà noté.")).toBeVisible();
    expect(within(sheet).queryByRole("button", { name: "Autre heure" })).toBeNull();
    await user.click(within(sheet).getByRole("button", { name: "Retirer" }));
    expect(await within(sheet).findByText("Refusé : rien n'est noté")).toBeVisible();
    expect(sent(api)).toEqual([[DECIDE, { confirm: [], refuse: ["DM 3"] }]]);
  });

  it("un rappel passé demande une autre heure, puis attend encore d'être coché", async () => {
    const past = line("r1", { label: "Appeler", problem: "Cette heure est déjà passée.", retimable: true });
    const { api, user, sheet } = await open([past]);
    await user.click(within(sheet).getByRole("button", { name: "Autre heure" }));
    await user.type(within(sheet).getByLabelText("Autre heure"), "09:00");
    await user.click(within(sheet).getByRole("button", { name: "Aujourd'hui" })); // il est 14 h 20
    await waitFor(() => {
      expect(sent(api)).toHaveLength(1);
    });
    expect(within(sheet).getByText("Cette heure est déjà passée.")).toBeVisible();
    await user.click(within(sheet).getByRole("button", { name: "Demain" }));
    expect(await within(sheet).findByRole("checkbox", { name: /le 2026-11-19 à 09:00/ })).not.toBeChecked();
    expect(sent(api).at(-1)).toEqual(["/api/v1/tools/confirmations/r1/retime", { day: "2026-11-19", hour: "09:00" }]);
  });

  it("ouvre la conversation où c'était dit, et dit combien il en reste", async () => {
    const { sheet } = await open([line("DM 3"), line("TP 4", { origin: null })], 3);
    expect(within(sheet).getAllByRole("link")).toHaveLength(1);
    expect(within(sheet).getByRole("link", { name: "Ouvrir la conversation : Maths : DM 3" })).toHaveAttribute(
      "href",
      "/c/11111111-1111-4111-8111-111111111111",
    );
    expect(within(sheet).getByText("Et 3 de plus, après celles-ci.")).toBeVisible();
  });
});
