/**
 * « Noter » (PR 62, D-AC), contre le faux backend : présent sur chaque page (même quand
 * l'assistant est désactivé) sauf en conversation, idée, devoir ou projet, refus lisibles sans
 * perdre le texte, appui long qui le déplace, côté réglable sans geste, accessibilité.
 */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { emptyToday, installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

import { dueChoices } from "./due";

async function openCapture() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Noter" }));
  const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });
  return { user, dialog, field: within(dialog).getByLabelText("Quelle idée ?") };
}

describe("noter une idée", () => {
  it.each(["/", "/today", "/memoire", "/projets", "/donnees"])("le bouton est visible sur %s", async (path) => {
    installFakeApi({ loggedIn: true });
    renderApp(path);
    expect(await screen.findByRole("button", { name: "Noter" })).toBeVisible();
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

  it("fermer garde la page telle quelle", async () => {
    const api = installFakeApi({ loggedIn: true });
    renderApp("/today");
    const { user, dialog, field } = await openCapture();

    await user.type(field, "Pas maintenant");
    await user.click(within(dialog).getByRole("button", { name: "Fermer" }));

    expect(api.captures).toEqual([]);
    expect(screen.getByRole("button", { name: "Noter" })).toHaveFocus();
  });

  it("reste disponible quand l'assistant est désactivé", async () => {
    const api = installFakeApi({ loggedIn: true, assistantEnabled: false });
    renderApp("/");
    const { user, field } = await openCapture();

    await user.type(field, "Idée sans assistant{Enter}");

    expect(await screen.findByRole("status")).toHaveTextContent("Idée notée");
    expect(api.captures).toEqual(["Idée sans assistant"]);
  });

  it("s'efface dans une conversation, où l'on écrit déjà", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/nouvelle");
    await screen.findByLabelText("Message à Lorakus");
    expect(screen.queryByRole("button", { name: "Noter" })).toBeNull();
  });

  it("n'a pas de défaut d'accessibilité détectable, fenêtre ouverte", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/today");
    await openCapture();

    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});

const COURSE = { id: "c1", name: "Statistiques" };
const pick = (name: string) => screen.getByRole("button", { name });

describe("noter un devoir", () => {
  it("demande la date et le cours, puis l'ajoute", async () => {
    // Le faux serveur est au mercredi 18 novembre 2026.
    const api = installFakeApi({ loggedIn: true, courses: [COURSE], today: emptyToday() });
    renderApp("/");
    const { user, field } = await openCapture();
    await user.type(field, "Exercices 4 à 9");
    await user.click(pick("Devoir"));
    expect(screen.getByLabelText("Quel devoir ?")).toHaveValue("Exercices 4 à 9");
    expect(await screen.findByRole("button", { name: "Statistiques" })).toBeVisible();
    const days = within(await screen.findByRole("group", { name: "Pour quand" }));
    await days.findByRole("button", { name: "Vendredi" });
    expect(days.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Demain",
      "Vendredi",
      "Lundi",
      "Dans 7 jours",
      "Autre date",
    ]);
    expect(pick("Noter")).toBeDisabled();
    await user.click(pick("Vendredi"));
    expect(pick("Noter")).toBeDisabled();
    await user.click(pick("Statistiques"));
    await user.click(pick("Noter"));

    expect(await screen.findByRole("status")).toHaveTextContent("Devoir noté");
    expect(api.requests.find((r) => r.method === "POST")?.body).toEqual({
      course_id: "c1",
      kind: "assignment",
      title: "Exercices 4 à 9",
      due_on: "2026-11-20",
      weight: null,
      estimate_minutes: null,
    });
  });

  it("prend une autre date", async () => {
    const api = installFakeApi({ loggedIn: true, courses: [COURSE], today: emptyToday() });
    renderApp("/academic");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Devoir" }));
    // Sur la page Cours, rien à choisir : c'est un devoir.
    expect(screen.queryByRole("group", { name: "Quoi noter" })).toBeNull();
    const dialog = within(await screen.findByRole("dialog", { name: "Noter un devoir" }));
    await user.type(dialog.getByLabelText("Quel devoir ?"), "Exposé");
    await user.click(await dialog.findByRole("button", { name: "Statistiques" }));
    await user.click(dialog.getByRole("button", { name: "Autre date" }));
    fireEvent.change(dialog.getByLabelText("Date du devoir"), { target: { value: "2026-12-04" } });
    await user.click(dialog.getByRole("button", { name: "Noter" }));
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(api.requests.find((r) => r.method === "POST")?.body).toMatchObject({ due_on: "2026-12-04" });
  });

  it("sans cours, mène à la page Cours", async () => {
    installFakeApi({ loggedIn: true, today: emptyToday() });
    renderApp("/");
    const { user, dialog } = await openCapture();
    await user.click(pick("Devoir"));
    expect(await within(dialog).findByRole("link", { name: "Cours" })).toHaveAttribute("href", "/academic");
  });

  it.each([
    ["2026-11-18", ["2026-11-19 Demain", "2026-11-20 Vendredi", "2026-11-23 Lundi", "2026-11-25 Dans 7 jours"]],
    ["2026-11-19", ["2026-11-20 Demain", "2026-11-23 Lundi", "2026-11-26 Dans 7 jours"]],
    ["2026-11-20", ["2026-11-21 Demain", "2026-11-23 Lundi", "2026-11-27 Dans 7 jours"]],
    ["2026-12-31", ["2027-01-01 Demain", "2027-01-04 Lundi", "2027-01-07 Dans 7 jours"]],
  ])("le %s, ne propose jamais deux fois la même date", (today, expected) => {
    expect(dueChoices(today).map((c) => `${c.iso} ${c.label}`)).toEqual(expected);
  });
});

it("crée un projet, et la page le montre", async () => {
  installFakeApi({ loggedIn: true });
  renderApp("/projets");
  const { user, field } = await openCapture();
  await user.click(pick("Projet"));
  await user.type(field, "Appli de recettes{Enter}");
  expect(await screen.findByRole("status")).toHaveTextContent("Projet créé");
  expect(await screen.findByRole("heading", { name: "Appli de recettes" })).toBeVisible();
});

describe("la place du bouton", () => {
  const AREA = { left: 0, top: 0, right: 412, bottom: 800, width: 412, height: 800 } as DOMRect;
  const BOX = { left: 280, top: 726, right: 396, bottom: 784, width: 116, height: 58 } as DOMRect;

  /** Pose le bouton dans une page de 412 × 800 (jsdom ne mesure rien), et un doigt au milieu. */
  async function finger() {
    const button = await screen.findByRole("button", { name: "Noter" });
    vi.spyOn(button, "getBoundingClientRect").mockReturnValue(BOX);
    Object.defineProperty(button, "offsetParent", { value: { getBoundingClientRect: () => AREA } });
    const touch = (clientX: number, clientY: number) => ({ clientX, clientY, pointerId: 1, pointerType: "touch", button: 0 });
    return { button, touch };
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it("un appui long le déplace, et il garde sa place d'une ouverture à l'autre", async () => {
    installFakeApi({ loggedIn: true });
    const { unmount } = renderApp("/");
    const { button, touch } = await finger();
    fireEvent.pointerDown(button, touch(338, 755));
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(button).toHaveAttribute("data-lifted");
    fireEvent.pointerMove(button, touch(60, 400));
    fireEvent.pointerUp(button, touch(60, 400));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button).not.toHaveAttribute("data-lifted");
    expect(button.style.left).toBe("16px");
    unmount();
    renderApp("/reglages");
    const again = await screen.findByRole("button", { name: "Noter" });
    expect(again.style.left).toBe("16px");
    expect(again.style.bottom).toContain("0.5"); // 355 px au-dessus du bas, sur 710 possibles
  });

  it("ne sort jamais de la page", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    const { button, touch } = await finger();
    fireEvent.pointerDown(button, touch(338, 755));
    act(() => {
      vi.advanceTimersByTime(500);
    });
    fireEvent.pointerMove(button, touch(-500, -900));
    expect(button.style.translate).toBe("-264px -710px"); // 16 px du bord gauche et du haut
    fireEvent.pointerUp(button, touch(-500, 5000));
    expect(JSON.parse(localStorage.getItem("lorakus.capture.place") ?? "")).toEqual({ left: true, up: 0 });
  });

  it("un appui bref ouvre la feuille, un glissement ne fait rien", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    const { button, touch } = await finger();
    fireEvent.pointerDown(button, touch(338, 755));
    fireEvent.pointerMove(button, touch(338, 700));
    fireEvent.pointerUp(button, touch(338, 700));
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(localStorage.getItem("lorakus.capture.place")).toBeNull();

    fireEvent.pointerDown(button, touch(338, 755));
    fireEvent.pointerUp(button, touch(338, 755));
    expect(await screen.findByRole("dialog", { name: "Noter une idée" })).toBeVisible();
  });

  it("change de côté depuis Réglages, sans geste", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/reglages");
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(await screen.findByRole("button", { name: "Bouton Noter à droite" }));
    expect(screen.getByRole("button", { name: "Bouton Noter à gauche" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Noter" }).style.left).toBe("16px");
  });

  it("une place illisible ne casse rien", async () => {
    localStorage.setItem("lorakus.capture.place", '{"left":1,"up":"haut"}');
    installFakeApi({ loggedIn: true });
    renderApp("/");
    expect((await screen.findByRole("button", { name: "Noter" })).style.right).toBe("16px");
  });
});
