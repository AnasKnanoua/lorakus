/** Page « Rappels », contre le faux backend : l'entrée, la liste, changer, supprimer, déjà parti. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import type { Reminders, Upcoming } from "@/api/reminders";
import { emptyToday, installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

const DENTIST: Upcoming = {
  id: "00000000-0000-4000-8000-0000000000a1",
  text: "Appeler le dentiste",
  at: "2026-11-20T14:00:00Z",
  date: "2026-11-20",
  time: "15:00",
  when: "vendredi 20 novembre 2026 à 15:00",
};
const BREAD: Upcoming = {
  id: "00000000-0000-4000-8000-0000000000a2",
  text: "Acheter du pain",
  at: "2026-11-21T09:00:00Z",
  date: "2026-11-21",
  time: "10:00",
  when: "samedi 21 novembre 2026 à 10:00",
};
const REVISION: Reminders["recurring"][number] = {
  key: "revision.daily",
  text: "Session de révision",
  when: "tous les jours, à 18:00",
  next_when: null,
  url: "/revisions",
};
const all = (more: Partial<Reminders> = {}): Reminders => ({ upcoming: [DENTIST, BREAD], recurring: [], notice: null, ...more });
const start = (upcoming: Reminders | null = all()) => installFakeApi({ loggedIn: true, today: emptyToday(), upcoming });
const rows = async () =>
  within(await screen.findByRole("list", { name: "À venir" }))
    .getAllByRole("listitem")
    .map((li) => li.textContent);

async function open(name: RegExp) {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name }));
  return user;
}

describe("la page Rappels", () => {
  it("s'ouvre depuis Mes choses, qui dit combien il y en a", async () => {
    start();
    const { router } = renderApp("/");
    await userEvent.setup().click(await screen.findByRole("link", { name: "Rappels 2 à venir" }));
    expect(router.state.location.pathname).toBe("/rappels");
    expect(await rows()).toEqual([
      "Appeler le dentiste vendredi 20 novembre 2026 à 15:00",
      "Acheter du pain samedi 21 novembre 2026 à 10:00",
      "Demander un rappel ",
    ]);
    expect(screen.getByRole("link", { name: "Retour à Mes choses" })).toBeVisible();
    // Rien à dire : ni avertissement, ni groupe vide.
    expect(screen.queryByRole("link", { name: "Activer" })).toBeNull();
    expect(screen.queryByText("Réguliers")).toBeNull();
  });

  it("vide, dit où en demander un", async () => {
    start(all({ upcoming: [] }));
    const { router } = renderApp("/rappels");
    expect(await screen.findByText("Rien à venir.")).toBeVisible();
    await userEvent.setup().click(screen.getByRole("link", { name: "Demander un rappel" }));
    expect(router.state.location.pathname).toBe("/nouvelle");
  });

  it("montre les réguliers, sans les changer ici, et prévient si les notifications sont coupées", async () => {
    start(all({ recurring: [REVISION, { ...REVISION, key: "x", text: "Autre", url: "https://ailleurs.example" }], notice: "Aucune notification n'est activée : ces rappels s'afficheront seulement dans Ma journée." }));
    renderApp("/rappels");
    expect(await screen.findByRole("link", { name: "Session de révision tous les jours, à 18:00" })).toHaveAttribute("href", "/revisions");
    // Une adresse d'ailleurs n'est jamais un lien.
    expect(screen.getByText("Autre").closest("a")).toBeNull();
    expect(screen.getByText("Aucune notification n'est activée : ces rappels s'afficheront seulement dans Ma journée.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Activer" })).toHaveAttribute("href", "/notifications");
  });

  it("une panne le dit, et « Réessayer » relit", async () => {
    const api = start(null);
    renderApp("/rappels");
    expect(await screen.findByRole("alert", {}, { timeout: 8000 })).toHaveTextContent("Tes rappels n'ont pas pu être lus.");
    api.upcoming = all();
    await userEvent.setup().click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await rows()).toHaveLength(3);
  }, 12_000);

  it("change le jour et l'heure, puis change encore (l'identifiant est nouveau)", async () => {
    const api = start();
    renderApp("/rappels");
    const user = await open(/^Appeler le dentiste/);
    const form = within(await screen.findByRole("form", { name: "Changer le moment" }));
    expect(form.getByLabelText("Heure")).toHaveValue("15:00");
    expect(form.getByRole("button", { name: "Changer" })).toBeDisabled(); // rien n'a changé
    await user.click(form.getByRole("button", { name: /^Jour vendredi 20 novembre/ }));
    await user.click(await screen.findByRole("button", { name: /^dimanche 22 novembre/ }));
    await user.clear(form.getByLabelText("Heure"));
    expect(form.getByRole("button", { name: "Changer" })).toBeDisabled(); // sans heure, rien ne part
    await user.type(form.getByLabelText("Heure"), "09:30");
    await user.click(await form.findByRole("button", { name: "Changer" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await waitFor(async () => {
      expect((await rows())[1]).toBe("Appeler le dentiste le 2026-11-22 à 09:30"); // la phrase du serveur
    });
    const patches = () => api.requests.filter((r) => r.method === "PATCH");
    expect(patches()[0]).toMatchObject({ path: `/api/v1/reminders/${DENTIST.id}`, body: { date: "2026-11-22", time: "09:30" } });

    await user.click(screen.getByRole("button", { name: /^Appeler le dentiste/ }));
    await user.clear(await screen.findByLabelText("Heure"));
    await user.type(screen.getByLabelText("Heure"), "11:00");
    await user.click(screen.getByRole("button", { name: "Changer" }));
    await waitFor(() => {
      expect(api.upcoming?.upcoming[1]).toMatchObject({ text: "Appeler le dentiste", time: "11:00" });
    });
    expect(patches()[1]?.path).not.toBe(patches()[0]?.path);
  });

  it("montre le refus du serveur tel quel, et garde la feuille", async () => {
    start();
    renderApp("/rappels");
    const user = await open(/^Appeler le dentiste/);
    await user.click(await screen.findByRole("button", { name: /^Jour/ }));
    await user.click(await screen.findByRole("button", { name: /^mercredi 18 novembre/ }));
    await user.clear(await screen.findByLabelText("Heure"));
    await user.type(screen.getByLabelText("Heure"), "09:00");
    await user.click(screen.getByRole("button", { name: "Changer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cette heure est déjà passée.");
    expect(screen.getByLabelText("Heure")).toHaveValue("09:00");
  });

  it("supprime après la question", async () => {
    const api = start();
    renderApp("/rappels");
    const user = await open(/^Appeler le dentiste/);
    await user.click(await screen.findByRole("button", { name: "Supprimer" }));
    const question = within(await screen.findByRole("alertdialog", { name: "Supprimer « Appeler le dentiste » ?" }));
    expect(api.upcoming?.upcoming).toHaveLength(2);
    await user.click(question.getByRole("button", { name: "Supprimer" }));
    await waitFor(async () => {
      expect(await rows()).toHaveLength(2);
    });
    expect(api.upcoming?.upcoming.map((r) => r.text)).toEqual(["Acheter du pain"]);
  });

  it.each(["Changer", "Supprimer"])("déjà parti au moment de « %s » : le dit, et relit la liste", async (action) => {
    const api = start();
    renderApp("/rappels");
    const user = await open(/^Appeler le dentiste/);
    await screen.findByLabelText("Heure");
    api.upcoming = all({ upcoming: [BREAD] });
    if (action === "Changer") {
      await user.clear(screen.getByLabelText("Heure"));
      await user.type(screen.getByLabelText("Heure"), "16:00");
      await user.click(screen.getByRole("button", { name: "Changer" }));
    } else {
      await user.click(screen.getByRole("button", { name: "Supprimer" }));
      await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Supprimer" }));
    }
    expect(await screen.findByText("Ce rappel est déjà parti, ou supprimé.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "OK" }));
    await waitFor(async () => {
      expect(await rows()).toHaveLength(2);
    });
  });

  it("n'a pas de défaut d'accessibilité détectable, feuille ouverte", async () => {
    start(all({ recurring: [REVISION], notice: "Aucune notification n'est activée : ces rappels s'afficheront seulement dans Ma journée." }));
    renderApp("/rappels");
    const check = async () => {
      const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
      expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
    };
    await rows();
    await check();
    await open(/^Appeler le dentiste/);
    await screen.findByLabelText("Heure");
    await check();
  });
});
