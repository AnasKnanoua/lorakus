/**
 * « Quoi faire ? » (PR 65b), contre le faux backend : une seule chose à la fois, passer à la
 * suivante sans rien enregistrer, commencer (le rappel se tait), terminer, et les listes vides.
 */
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { installFakeApi, type FakeNextTask, type FakeState } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

const SIGNAL = "11111111-2222-3333-4444-555555555555";
const REPORT: FakeNextTask = {
  id: "t1",
  title: "Écrire le plan",
  part_of: "Rapport",
  reason: "En retard : c'était à rendre hier (dimanche 22 novembre 2026).",
  overdue: true,
  estimate_minutes: 90,
  open_steps: 0,
  signal_id: SIGNAL,
};
const PROJECT: FakeNextTask = {
  id: "t2",
  title: "Site : choisir un nom",
  part_of: null,
  reason: "Sans date limite.",
  overdue: false,
  estimate_minutes: null,
  open_steps: 0,
  signal_id: null,
};

function ask(next: FakeState["next"] = [REPORT, PROJECT], path = "/maintenant") {
  const state = installFakeApi({ loggedIn: true, next });
  return { state, user: userEvent.setup(), ...renderApp(path) };
}

const heading = (name: string | RegExp) => screen.findByRole("heading", { level: 1, name });
const button = (name: string) => screen.getByRole("button", { name });
const posts = (state: FakeState) => state.requests.filter((r) => r.method === "POST").map((r) => r.path);

describe("une seule chose à la fois", () => {
  it.each(["/", "/today"])("le bouton est sur la page %s", async (path) => {
    const { user, router } = ask(undefined, path);
    await user.click(await screen.findByRole("link", { name: "Quoi faire ?" }));
    expect(await heading("Écrire le plan")).toBeVisible();
    expect(router.state.location.pathname).toBe("/maintenant");
  });

  it("montre la première, sa raison et sa durée, et rien d'autre", async () => {
    const { state } = ask();
    await heading("Écrire le plan");
    expect(screen.getByText("Étape de « Rapport ».")).toBeVisible();
    expect(screen.getByText(REPORT.reason)).toHaveClass("text-danger");
    expect(screen.getByText(/Environ 1 h 30\./)).toBeVisible();
    expect(screen.queryByText(PROJECT.title)).toBeNull();
    expect(posts(state)).toEqual([]);
    expect((await axe.run(document.body)).violations).toEqual([]);
  });

  it("« Autre chose » passe à la suivante sans rien enregistrer, puis fait le tour", async () => {
    const { state, user } = ask();
    await heading("Écrire le plan");
    await user.click(button("Autre chose"));
    expect(await heading("Site : choisir un nom")).toHaveFocus();
    expect(screen.getByText("Sans date limite.")).not.toHaveClass("text-danger");
    expect(screen.queryByText(/Environ|Étape de/)).toBeNull();
    await user.click(button("Autre chose"));
    expect(await heading("C'est tout ce que j'ai à te proposer.")).toHaveFocus();
    await user.click(button("Revoir depuis le début"));
    expect(await heading("Écrire le plan")).toHaveFocus();
    expect(posts(state)).toEqual([]);
  });
});

describe("commencer", () => {
  it("ferme le rappel en cours de la tâche", async () => {
    const { state, user } = ask();
    await heading("Écrire le plan");
    await user.click(button("Je commence"));
    expect(await heading("C'est parti.")).toHaveFocus();
    expect(screen.getByText(/Son rappel ne sonnera plus/)).toBeVisible();
    expect(posts(state)).toEqual([`/api/v1/notifications/cards/${SIGNAL}/close`]);
  });

  it("sans rappel, n'enregistre rien et ne parle pas de rappel", async () => {
    const { state, user } = ask([PROJECT]);
    await heading(PROJECT.title);
    await user.click(button("Je commence"));
    await heading("C'est parti.");
    expect(screen.queryByText(/rappel/)).toBeNull();
    expect(posts(state)).toEqual([]);
  });

  it("la tâche commencée reste à l'écran même si la liste change", async () => {
    const { state, user, queryClient } = ask();
    await heading("Écrire le plan");
    await user.click(button("Je commence"));
    await heading("C'est parti.");
    state.next = [PROJECT];
    await act(() => queryClient.invalidateQueries({ queryKey: ["planning"] }));
    expect(await heading("C'est parti.")).toBeVisible();
    expect(screen.getByText(/^Écrire le plan\./)).toBeVisible();
  });

  it("un échec le dit, et ne prétend pas que c'est parti", async () => {
    const { state, user } = ask();
    await heading("Écrire le plan");
    state.next = []; // le faux backend refuse alors ce rappel (404)
    await user.click(button("Je commence"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Le serveur n'a pas confirmé ta réponse.");
    expect(await heading("Écrire le plan")).toBeVisible();
  });
});

describe("terminer", () => {
  it("demande d'abord le temps passé, puis propose la suite", async () => {
    const { state, user } = ask();
    await heading("Écrire le plan");
    await user.click(button("J'ai fini"));
    expect(await heading("Terminer « Écrire le plan » ?")).toHaveFocus();
    await user.click(button("Pas encore fini"));
    expect(await heading("Écrire le plan")).toHaveFocus();
    expect(posts(state)).toEqual([]);
    await user.click(button("J'ai fini"));
    await user.click(button("1 h"));
    expect(await heading("C'est terminé. Bravo.")).toHaveFocus();
    expect(state.requests.find((r) => r.method === "POST")).toMatchObject({
      path: "/api/v1/planning/tasks/t1/complete",
      body: { actual_minutes: 60 },
    });
    await user.click(button("Et maintenant ?"));
    expect(await heading(PROJECT.title)).toBeVisible();
  });

  it("une tâche supprimée entre-temps le dit, et laisse passer à autre chose", async () => {
    const { state, user } = ask();
    await heading("Écrire le plan");
    await user.click(button("J'ai fini"));
    state.next = [PROJECT];
    await user.click(button("Sans préciser"));
    await heading("Cette tâche n'existe plus.");
    await user.click(button("Et maintenant ?"));
    expect(await heading(PROJECT.title)).toBeVisible();
  });
});

describe("rien à proposer", () => {
  it("aucune tâche ouverte : propose de noter quelque chose", async () => {
    const { user } = ask([]);
    const panel = (await heading("Rien à faire pour l'instant.")).parentElement;
    if (!panel) throw new Error("écran absent");
    expect(screen.getByRole("link", { name: "Un devoir" })).toHaveAttribute("href", "/academic");
    expect(screen.getByRole("link", { name: "Un projet" })).toHaveAttribute("href", "/projets");
    expect((await axe.run(document.body)).violations).toEqual([]);
    await user.click(within(panel).getByRole("button", { name: "Noter une idée" }));
    expect(await screen.findByRole("dialog", { name: "Noter une idée" })).toBeVisible();
  });

  it("une panne propose de réessayer", async () => {
    const { state, user } = ask(null);
    expect(await screen.findByRole("alert", {}, { timeout: 8000 })).toHaveTextContent("Impossible de choisir une tâche.");
    state.next = [PROJECT];
    await user.click(button("Réessayer"));
    expect(await heading(PROJECT.title)).toBeVisible();
  }, 12_000);
});
