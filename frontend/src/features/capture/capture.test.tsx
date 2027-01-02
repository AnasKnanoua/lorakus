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

async function openCapture() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Noter" }));
  const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });
  return { user, dialog, field: within(dialog).getByLabelText("Quelle idée ?") };
}

describe("noter une idée", () => {
  it.each(["/", "/today", "/revisions", "/projets/p1", "/donnees"])("le bouton est visible sur %s", async (path) => {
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

    expect(await screen.findByText("Idée notée")).toBeVisible();
    expect(api.captures).toEqual(["Une appli pour réviser"]);
    expect(api.ideas.map((i) => i.text)).toEqual(["Une appli pour réviser"]);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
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

    expect(await screen.findByText("Idée notée")).toBeVisible();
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
const pick = (name: string | RegExp) => screen.getByRole("button", { name });

const posted = (api: ReturnType<typeof installFakeApi>) =>
  api.requests.find((r) => r.method === "POST" && r.path.endsWith("/assessments"))?.body;

describe("noter un devoir", () => {
  // Le faux serveur est au mercredi 18 novembre 2026.
  async function homework(options: Parameters<typeof installFakeApi>[0] = {}) {
    const api = installFakeApi({ loggedIn: true, courses: [COURSE], today: emptyToday(), ...options });
    renderApp("/");
    const { user, field } = await openCapture();
    await user.click(pick("Devoir"));
    return { api, user, field };
  }

  it("une phrase suffit : le jour et le cours se lisent dedans, et se voient", async () => {
    const { api, user, field } = await homework();
    expect(screen.getByLabelText("Quel devoir ?")).toHaveFocus(); // le clavier reste ouvert
    expect(pick("Pour Choisir")).toBeVisible();
    expect(await screen.findByRole("button", { name: "Cours Aucun" })).toBeVisible();
    await waitFor(() => {
      expect(api.requests.some((r) => r.path.endsWith("/planning/today"))).toBe(true);
    });

    await user.type(field, "TP de stats pour vendredi");
    expect(await screen.findByRole("button", { name: /^Pour vendredi 20 novembre/ })).toBeVisible();
    expect(pick("Cours Statistiques")).toBeVisible();
    await user.keyboard("{Enter}");

    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(posted(api)).toEqual({
      course_id: "c1",
      kind: "assignment",
      title: "TP de stats",
      due_on: "2026-11-20",
      weight: null,
      estimate_minutes: null,
    });
  });

  it("la liste des cours pas encore lue ne fait pas perdre le cours écrit", async () => {
    const api = installFakeApi({ loggedIn: true, courses: [COURSE], today: emptyToday() });
    const real = globalThis.fetch;
    let broken = true;
    vi.stubGlobal("fetch", (input: Request) =>
      broken && new URL(input.url).pathname.endsWith("/academic/courses")
        ? Promise.reject(new TypeError("réseau"))
        : real(input),
    );
    renderApp("/");
    const { user, field } = await openCapture();
    await user.click(pick("Devoir"));
    expect(pick("Cours …")).toBeVisible(); // pas « Aucun » : on ne sait pas encore
    await user.type(field, "TP de stats pour vendredi");
    await screen.findByRole("button", { name: /^Pour vendredi 20 novembre/ });
    await user.click(pick("Noter"));
    // Après les nouvelles tentatives (1 s puis 2 s).
    expect(await screen.findByRole("alert", {}, { timeout: 8000 })).toBeVisible();
    expect(posted(api)).toBeUndefined();
    expect(field).toHaveValue("TP de stats pour vendredi");

    broken = false;
    await user.click(pick("Réessayer"));
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(posted(api)).toMatchObject({ title: "TP de stats", course_id: "c1" });
  }, 15_000);

  it("le jour manquant se demande au moment de noter, jamais le cours", async () => {
    const { api, user, field } = await homework();
    await user.type(field, "Exercices 4 à 9");
    expect(pick("Pour Choisir")).toBeVisible();
    await user.click(pick("Noter"));
    expect(posted(api)).toBeUndefined();

    const days = within(await screen.findByRole("dialog", { name: "Pour quand ?" }));
    expect(await days.findByRole("button", { name: /^mardi 17 novembre/ })).toBeDisabled();
    await user.click(days.getByRole("button", { name: "Mois suivant" }));
    await user.click(days.getByRole("button", { name: /^vendredi 4 décembre/ }));

    expect(await screen.findByRole("button", { name: /^Pour vendredi 4 décembre/ })).toBeVisible();
    expect(screen.queryByRole("dialog", { name: "Quel cours ?" })).toBeNull();
    expect(pick("Cours Aucun")).toBeVisible();
    expect(posted(api)).toBeUndefined(); // il voit avant de noter
    await user.click(pick("Noter"));
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(posted(api)).toMatchObject({ title: "Exercices 4 à 9", due_on: "2026-12-04", course_id: null });
  });

  it("« Je ne sais pas encore » : noté sans date ; un jour écrit ensuite le remplace", async () => {
    const { api, user, field } = await homework();
    await user.type(field, "Exposé");
    await user.click(pick("Noter"));
    await user.click(await screen.findByRole("button", { name: "Je ne sais pas encore" }));
    expect(await screen.findByRole("button", { name: "Pour à préciser" })).toBeVisible();

    await user.type(field, " vendredi");
    expect(await screen.findByRole("button", { name: /^Pour vendredi 20 novembre/ })).toBeVisible();
    await user.click(pick(/^Pour vendredi/));
    await user.click(await screen.findByRole("button", { name: "Je ne sais pas encore" }));
    await user.click(await screen.findByRole("button", { name: "Noter" }));
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(posted(api)).toMatchObject({ due_on: null, course_id: null });
  });

  it("« Sans cours » l'emporte sur le cours que dit la phrase, jusqu'à ce qu'elle en dise un autre", async () => {
    const { api, user, field } = await homework({ courses: [COURSE, { id: "c2", name: "CSEC 504" }] });
    await user.type(field, "Lire un article de stats pour vendredi");
    await user.click(await screen.findByRole("button", { name: "Cours Statistiques" }));
    await user.click(await screen.findByRole("button", { name: "Sans cours" }));
    expect(await screen.findByRole("button", { name: "Cours Aucun" })).toBeVisible();
    await user.clear(field);
    await user.type(field, "TP de csec504 pour vendredi");
    expect(await screen.findByRole("button", { name: "Cours CSEC 504" })).toBeVisible();
    await user.click(pick("Cours CSEC 504"));
    await user.click(await screen.findByRole("button", { name: "Sans cours" }));
    await user.click(await screen.findByRole("button", { name: "Noter" }));
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(posted(api)).toMatchObject({ title: "TP de csec504", course_id: null });
  });

  it("un appui corrige ce qui est compris ; un jour écrit ensuite le remplace", async () => {
    const { user, field } = await homework();
    await user.type(field, "TP pour vendredi");
    await user.click(await screen.findByRole("button", { name: /^Pour vendredi 20 novembre/ }));
    const days = within(await screen.findByRole("dialog", { name: "Pour quand ?" }));
    expect(days.getByRole("button", { name: /^vendredi 20 novembre/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(days.getByRole("button", { name: "Dans 7 jours" }));
    expect(await screen.findByRole("button", { name: /^Pour mercredi 25 novembre/ })).toBeVisible();
    // Une correction ne pose pas la question suivante.
    expect(screen.queryByRole("dialog", { name: "Quel cours ?" })).toBeNull();

    await user.type(field, " non, de stats");
    expect(await screen.findByRole("button", { name: /^Pour mercredi 25 novembre/ })).toBeVisible();
    await user.clear(field);
    await user.type(field, "TP pour demain");
    expect(await screen.findByRole("button", { name: /^Pour jeudi 19 novembre/ })).toBeVisible();
  });

  it("un nouveau cours se crée sans quitter la feuille", async () => {
    const { api, user, field } = await homework();
    await user.type(field, "TP de stats pour vendredi"); // tout est compris : prêt à noter
    await user.click(await screen.findByRole("button", { name: "Cours Statistiques" }));
    await user.click(await screen.findByRole("button", { name: "Nouveau cours" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Nouveau cours" }));
    await user.type(sheet.getByLabelText("Nom du cours"), "Réseaux{Enter}");

    expect(await screen.findByRole("button", { name: "Cours Réseaux" })).toBeVisible();
    expect(field).toHaveValue("TP de stats pour vendredi");
    expect(posted(api)).toBeUndefined(); // Entrée ajoute le cours, elle ne note pas le devoir
    expect(api.courses.map((c) => c.name)).toEqual(["Statistiques", "Réseaux"]);
  });

  it("sans aucun cours, un devoir se note quand même ; toucher « Cours » en crée un", async () => {
    const { api, user, field } = await homework({ courses: [] });
    await user.click(await screen.findByRole("button", { name: "Cours Aucun" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Nouveau cours" }));
    await user.click(sheet.getByRole("button", { name: "Fermer" }));
    await user.type(field, "DM pour vendredi{Enter}");
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(posted(api)).toMatchObject({ title: "DM", course_id: null });
  });

  it("cours désactivés : mène à la page Cours", async () => {
    await homework({ academicEnabled: false });
    const dialog = screen.getByRole("dialog");
    expect(await within(dialog).findByRole("link", { name: "Cours" })).toHaveAttribute("href", "/academic");
  });

  it("un examen suit les mêmes règles ; la page Cours ne propose que ces deux-là", async () => {
    const api = installFakeApi({ loggedIn: true, courses: [COURSE], today: emptyToday() });
    renderApp("/academic");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Devoir" }));
    const kinds = within(await screen.findByRole("group", { name: "Quoi noter" }));
    expect(kinds.getAllByRole("button").map((b) => b.textContent)).toEqual(["Devoir", "Examen"]);
    await user.click(kinds.getByRole("button", { name: "Examen" }));
    await user.type(screen.getByLabelText("Quel examen ?"), "Partiel de statistiques du 3 décembre");
    expect(await screen.findByRole("button", { name: /^Pour jeudi 3 décembre/ })).toBeVisible();
    await user.click(pick("Noter"));
    expect(await screen.findByText("Examen noté")).toBeVisible();
    expect(posted(api)).toMatchObject({ kind: "exam", due_on: "2026-12-03", course_id: "c1" });
  });

  it("n'a pas de défaut d'accessibilité détectable, calendrier puis cours ouverts", async () => {
    const { user } = await homework();
    const check = async () => {
      const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
      expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
    };
    await user.click(pick("Pour Choisir"));
    await screen.findByRole("dialog", { name: "Pour quand ?" });
    await check();
    await user.click(screen.getByRole("button", { name: "Demain" }));
    await user.click(await screen.findByRole("button", { name: "Cours Aucun" }));
    await screen.findByRole("dialog", { name: "Quel cours ?" });
    await check();
  });
});

it("crée un projet depuis une autre page", async () => {
  const state = installFakeApi({ loggedIn: true });
  renderApp("/today");
  const { user, field } = await openCapture();
  await user.click(pick("Projet"));
  await user.type(field, "Appli de recettes{Enter}");
  expect(await screen.findByText("Projet créé")).toBeVisible();
  expect(state.projects.map((p) => p.name)).toEqual(["Appli de recettes"]);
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
