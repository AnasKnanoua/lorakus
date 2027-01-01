/**
 * « Partager → Lorakus » (D-AL) : le vrai service worker (public/sw.js) reçoit le formulaire
 * qu'Android envoie, et l'application le montre dans « Noter ».
 */
import { onlineManager } from "@tanstack/react-query";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { beforeEach, describe, expect, it, vi } from "vitest";

import manifest from "../../../public/manifest.webmanifest?raw";
import worker from "../../../public/sw.js?raw";

import { emptyToday, installFakeApi } from "@/test/fakeApi";
import { fakeCaches } from "@/test/fakeCaches";
import { renderApp } from "@/test/renderApp";

import { lastShare, sharedText, type Fields } from "./share";

type Handler = (event: Record<string, unknown>) => void;

let phone: ReturnType<typeof fakeCaches>;
let network: ReturnType<typeof vi.fn>;
let on: Map<string, Handler>;

beforeEach(() => {
  phone = fakeCaches();
  vi.stubGlobal("caches", phone.storage);
  network = vi.fn(() => Promise.reject(new TypeError("réseau")));
  on = new Map();
  const self = {
    location,
    addEventListener: (name: string, handler: Handler) => on.set(name, handler),
    skipWaiting: () => undefined,
    clients: { claim: () => Promise.resolve() },
  };
  // eslint-disable-next-line @typescript-eslint/no-implied-eval, @typescript-eslint/no-unsafe-call -- le fichier servi tel quel
  new Function("self", "caches", "fetch", worker)(self, phone.storage, network);
});

function multipart(parts: Record<string, string>): Request {
  const rows = Object.entries(parts).map(
    ([name, value]) =>
      `--limite\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`,
  );
  return new Request(new URL("/partage", location.origin), {
    method: "POST",
    headers: { "content-type": "multipart/form-data; boundary=limite" },
    body: `${rows.join("")}--limite--\r\n`,
  });
}

/** jsdom remplace `File` : Node ne sait plus en lire un dans un formulaire, il est donné déjà lu. */
function withPhoto(): Request {
  const form = new FormData();
  form.set("text", new File(["octets"], "photo.png"));
  return Object.defineProperty(multipart({}), "formData", { value: () => Promise.resolve(form) });
}

/** Ce que répond le service worker ; nul s'il laisse passer. */
function through(request: Request, mode = "navigate"): Promise<Response | null> {
  Object.defineProperty(request, "mode", { value: mode });
  let answer: Promise<Response | null> = Promise.resolve(null);
  on.get("fetch")?.({ request, respondWith: (given: Promise<Response>) => (answer = given) });
  return answer;
}

const share = (parts: Partial<Fields>) => through(multipart(parts));
const page = (response: Response | null) => [response?.status, response?.headers.get("location")];
const to = (path: string) => [303, new URL(path, location.origin).href];

describe("le service worker", () => {
  it("garde le partage sur le téléphone, sans adresse ni réseau", async () => {
    expect(page(await share({ title: "Un titre", text: "mon secret" }))).toEqual(to("/"));
    expect(phone.shares()).toEqual([JSON.stringify({ title: "Un titre", text: "mon secret", url: "" })]);
    expect(network).not.toHaveBeenCalled();
  });

  it.each([
    ["vide", () => multipart({ title: " ", text: "\n" })],
    ["sans champ", () => multipart({})],
    ["une image", withPhoto],
    ["illisible", () => new Request(new URL("/partage", location.origin), { method: "POST", body: "n'importe quoi" })],
  ])("%s : rien n'est gardé, et la page le dit", async (_, request) => {
    expect(page(await through(request()))).toEqual(to("/partage"));
    expect(phone.shares()).toEqual([]);
  });

  it("plus de place : la page le dit au lieu d'une erreur", async () => {
    phone.state.full = true;
    expect(page(await share({ text: "Une idée" }))).toEqual(to("/partage"));
  });

  it("borne chaque champ, et le nombre de partages en attente", async () => {
    await share({ text: "a".repeat(100_000) });
    expect((JSON.parse(phone.shares()[0] ?? "") as Fields).text).toHaveLength(4096);
    for (let n = 1; n <= 12; n += 1) await share({ text: `partage ${String(n)}` });
    const kept = phone.shares().map((raw) => (JSON.parse(raw) as Fields).text);
    expect(kept).toHaveLength(10);
    expect([kept[0], kept[9]]).toEqual(["partage 3", "partage 12"]);
  });

  it("ne touche à aucun autre envoi", async () => {
    const post = (path: string) => new Request(new URL(path, location.origin), { method: "POST", body: "x" });
    expect(await through(post("/api/v1/capture"))).toBeNull();
    expect(await through(post("/partage/autre"))).toBeNull();
    expect(await through(multipart({ text: "x" }), "cors")).toBeNull();
    expect(await through(new Request("https://ailleurs.test/partage", { method: "POST", body: "x" }))).toBeNull();
    expect(phone.shares()).toEqual([]);
  });

  it("une nouvelle version de l'application ne perd pas un partage", async () => {
    await share({ text: "Une idée" });
    await phone.storage.open("lorakus-shell-v0");
    let done: Promise<unknown> = Promise.resolve();
    on.get("activate")?.({ waitUntil: (work: Promise<unknown>) => (done = work) });
    await done;
    expect(await phone.storage.keys()).toEqual(["lorakus-shares"]);
    expect(phone.shares()).toHaveLength(1);
  });

  it("le manifeste annonce cette adresse, en POST, du texte et des liens seulement", () => {
    expect((JSON.parse(manifest) as { share_target: unknown }).share_target).toEqual({
      action: "/partage",
      method: "POST",
      enctype: "multipart/form-data",
      params: { title: "title", text: "text", url: "url" },
    });
  });
});

describe("titre, texte et lien en une phrase", () => {
  const LINK = "https://exemple.test/a";
  it.each<[string, Partial<Fields>, string]>([
    ["un message", { text: "Penser au dentiste" }, "Penser au dentiste"],
    ["titre et lien", { title: "Un article", text: LINK }, `Un article ${LINK}`],
    ["le lien dans le texte et à part", { text: `Regarde ${LINK}`, url: LINK }, `Regarde ${LINK}`],
    ["le même lien, écrit autrement", { text: "https://Exemple.test.", url: "https://exemple.test/" }, "https://Exemple.test."],
    ["un lien plus long n'est pas le même", { text: `${LINK}/b`, url: LINK }, `${LINK}/b ${LINK}`],
    ["le titre redit dans le texte", { title: "Un article", text: `À lire : un article ${LINK}` }, `À lire : un article ${LINK}`],
    ["le texte redit dans le titre", { title: "Un article - Le site", text: `Un article ${LINK}` }, `Un article - Le site ${LINK}`],
    ["un mot du titre dans l'adresse ne compte pas", { title: "Exemple", text: LINK }, `Exemple ${LINK}`],
    ["un bout de mot non plus", { title: "Cartes", text: "art" }, "Cartes art"],
    ["le lien en titre", { title: LINK, text: LINK, url: LINK }, LINK],
    ["plusieurs lignes, comme le serveur l'écrira", { text: "Lait\r\n\r\n  pain\tœufs" }, "Lait pain œufs"],
    ["caractères invisibles et sens d'écriture inversé", { text: "a\u202Eb\u200B\u0000c" }, "ab c"],
    ["une moitié de caractère", { text: "ok\uD83D" }, "ok"],
    ["rien", {}, ""],
  ])("%s", (_, parts, expected) => {
    expect(sharedText({ title: "", text: "", url: "", ...parts })).toBe(expected);
  });

  it("au plus ce que la capture accepte", () => {
    expect(sharedText({ title: "t".repeat(4096), text: "x".repeat(4096), url: "" })).toHaveLength(4096);
  });
});

it("un partage illisible est jeté, pas demandé sans fin", async () => {
  await (await phone.storage.open("lorakus-shares")).put("/partage/1", new Response("{"));
  expect(await lastShare()).toBeNull();
  expect(phone.shares()).toEqual([]);
});

it("une panne du stockage n'efface rien", async () => {
  await share({ text: "Une idée" });
  phone.state.broken = true;
  expect(await lastShare()).toBeNull();
  phone.state.broken = false;
  expect(await lastShare()).toBe("Une idée");
});

/** La feuille ouverte par un partage. */
async function sheet() {
  const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });
  return { dialog, field: within(dialog).getByLabelText("Quelle idée ?"), note: within(dialog).queryByRole("button", { name: "Noter" }) };
}
const closed = () =>
  waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
const violations = async () =>
  (await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } })).violations.map((v) => `${v.id} : ${v.help}`);

describe("l'écran", () => {
  it("s'ouvre déjà rempli ; rien ne part sans un appui, puis un seul suffit", async () => {
    const api = installFakeApi({ loggedIn: true });
    await share({ title: "Un article", text: "https://exemple.test/a" });
    const { router } = renderApp("/");
    const { field, note } = await sheet();
    expect(field).toHaveValue("Un article https://exemple.test/a");
    expect(router.state.location.href).toBe("/");
    expect(await violations()).toEqual([]);
    expect(api.captures).toEqual([]);

    await userEvent.click(note as HTMLElement);
    expect(await screen.findByText("Idée notée")).toBeVisible();
    expect(api.captures).toEqual(["Un article https://exemple.test/a"]);
    await closed();
    expect(phone.shares()).toEqual([]);
  });

  it("se corrige avant de noter", async () => {
    const api = installFakeApi({ loggedIn: true });
    await share({ text: "Dentiste" });
    renderApp("/");
    const { field } = await sheet();
    await userEvent.type(field, " mardi{Enter}");
    expect(await screen.findByText("Idée notée")).toBeVisible();
    expect(api.captures).toEqual(["Dentiste mardi"]);
    await waitFor(() => {
      expect(phone.shares()).toEqual([]);
    });
  });

  it("devient un devoir d'un appui, avec son jour", async () => {
    const api = installFakeApi({ loggedIn: true, today: emptyToday() });
    await share({ text: "TP à rendre vendredi" });
    renderApp("/");
    await sheet();
    await userEvent.click(screen.getByRole("button", { name: "Devoir" }));
    await screen.findByRole("button", { name: /^Pour vendredi 20 novembre/ });
    await userEvent.click(screen.getByRole("button", { name: "Noter" }));
    expect(await screen.findByText("Devoir noté")).toBeVisible();
    expect(api.captures).toEqual([]);
    expect(phone.shares()).toEqual([]);
  });

  it("pas connecté : après la connexion, le partage est là", async () => {
    installFakeApi({ loggedIn: false, password: "secret" });
    await share({ text: "Une idée" });
    renderApp("/");
    await userEvent.type(await screen.findByLabelText("Adresse e-mail"), "a@exemple.test");
    await userEvent.type(screen.getByLabelText("Mot de passe"), "secret{Enter}");
    expect((await sheet()).field).toHaveValue("Une idée");
  });

  it("fermé : effacé du téléphone, encore écrit dans « Noter »", async () => {
    const api = installFakeApi({ loggedIn: true });
    await share({ text: "Une idée" });
    const first = renderApp("/");
    const { dialog } = await sheet();
    await userEvent.click(within(dialog).getByRole("button", { name: "Fermer" }));
    await closed();
    await waitFor(() => {
      expect(phone.shares()).toEqual([]);
    });
    await userEvent.click(screen.getByRole("button", { name: "Noter" }));
    expect((await sheet()).field).toHaveValue("Une idée");
    expect(api.captures).toEqual([]);

    first.unmount();
    renderApp("/");
    await screen.findByRole("button", { name: "Noter" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("une panne garde le texte et le partage ; « Réessayer » note", async () => {
    const api = installFakeApi({ loggedIn: true });
    const real = globalThis.fetch;
    let broken = true;
    vi.stubGlobal("fetch", (input: Request) =>
      broken && input.url.endsWith("/capture") ? Promise.reject(new TypeError("réseau")) : real(input),
    );
    await share({ text: "Une idée" });
    renderApp("/");
    const { dialog, field, note } = await sheet();
    await userEvent.click(note as HTMLElement);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Ça n'a pas été noté. Ton texte est toujours là.");
    expect(field).toHaveValue("Une idée");
    expect(phone.shares()).toHaveLength(1);

    broken = false;
    await userEvent.click(within(dialog).getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByText("Idée notée")).toBeVisible();
    expect(api.captures).toEqual(["Une idée"]);
  });

  it("hors ligne à l'ouverture : le partage est montré, « Réessayer » l'ouvre", async () => {
    installFakeApi({ loggedIn: true });
    const real = globalThis.fetch;
    let broken = true;
    vi.stubGlobal("fetch", (input: Request) => (broken ? Promise.reject(new TypeError("réseau")) : real(input)));
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    onlineManager.setOnline(false); // le réseau coupé pendant que la page est ouverte
    await share({ text: "Une idée" });
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Lorakus ne répond pas" })).toBeVisible();
    expect(screen.getByText("Une idée")).toBeVisible();
    expect(await violations()).toEqual([]);

    const retry = screen.getByRole("button", { name: "Réessayer" });
    await userEvent.click(retry);
    await waitFor(() => {
      expect(retry).toBeEnabled();
    });
    expect(screen.getByText("Une idée")).toBeVisible();

    broken = false;
    vi.restoreAllMocks();
    onlineManager.setOnline(true);
    await userEvent.click(retry);
    expect((await sheet()).field).toHaveValue("Une idée");
  });

  it("fermé pendant l'envoi : une panne se dit, et le partage reste", async () => {
    installFakeApi({ loggedIn: true });
    const real = globalThis.fetch;
    let fail: (reason: Error) => void = () => undefined;
    vi.stubGlobal("fetch", (input: Request) =>
      input.url.endsWith("/capture") ? new Promise((_, reject) => (fail = reject)) : real(input),
    );
    await share({ text: "Une idée" });
    renderApp("/");
    const { dialog, note } = await sheet();
    await userEvent.click(note as HTMLElement);
    await userEvent.click(within(dialog).getByRole("button", { name: "Fermer" }));
    await closed();
    fail(new TypeError("réseau"));
    expect(await screen.findByText("Ça n'a pas été noté. Ton texte est toujours là.")).toBeVisible();
    expect(phone.shares()).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Noter" }));
    const again = await sheet();
    expect(again.field).toHaveValue("Une idée");
    await userEvent.click(within(again.dialog).getByRole("button", { name: "Fermer" }));
    await waitFor(() => {
      expect(phone.shares()).toEqual([]);
    });
  });

  it("fermé pendant l'envoi, puis noté : effacé", async () => {
    installFakeApi({ loggedIn: true });
    const real = globalThis.fetch;
    let go: () => void = () => undefined;
    vi.stubGlobal("fetch", async (input: Request) => {
      if (input.url.endsWith("/capture")) await new Promise<void>((resolve) => (go = resolve));
      return real(input);
    });
    await share({ text: "Une idée" });
    renderApp("/");
    const { dialog, note } = await sheet();
    await userEvent.click(note as HTMLElement);
    await userEvent.click(within(dialog).getByRole("button", { name: "Fermer" }));
    await closed();
    expect(phone.shares()).toHaveLength(1);
    go();
    expect(await screen.findByText("Idée notée")).toBeVisible();
    await waitFor(() => {
      expect(phone.shares()).toEqual([]);
    });
  });

  it("un partage plus ancien ne remplace pas ce qu'on vient de commencer", async () => {
    installFakeApi({ loggedIn: true });
    await share({ text: "Le premier" });
    await share({ text: "Le second" });
    renderApp("/");
    await userEvent.click((await sheet()).note as HTMLElement);
    await closed();
    fireEvent.click(screen.getByRole("button", { name: "Noter" }));
    fireEvent.change((await sheet()).field, { target: { value: "Autre chose" } });
    await new Promise((resolve) => setTimeout(resolve, 600));
    expect((await sheet()).field).toHaveValue("Autre chose");
    expect(phone.shares()).toHaveLength(1);
  });

  it("une touche Entrée restée enfoncée n'est pas une réponse", async () => {
    const api = installFakeApi({ loggedIn: true });
    await share({ text: "Texte d'un autre site" });
    renderApp("/");
    const { field } = await sheet();
    fireEvent.keyDown(field, { key: "Enter", repeat: true });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(api.captures).toEqual([]);
    fireEvent.keyDown(field, { key: "Enter" });
    expect(await screen.findByText("Idée notée")).toBeVisible();
  });

  it("dans le métro : changer de page garde l'application et ce qui est écrit", async () => {
    installFakeApi({ loggedIn: true });
    const { router, queryClient } = renderApp("/");
    await userEvent.click(await screen.findByRole("button", { name: "Noter" }));
    await userEvent.type((await sheet()).field, "Une idée");
    await userEvent.keyboard("{Escape}");
    await closed();
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("réseau")));
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    await queryClient.invalidateQueries({ queryKey: ["me"], refetchType: "none" });
    await router.navigate({ to: "/reglages" });
    expect(await screen.findByRole("heading", { name: "Réglages" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Noter" }));
    expect((await sheet()).field).toHaveValue("Une idée");
    vi.restoreAllMocks();
  });

  it("une page en panne n'accuse pas la connexion", async () => {
    installFakeApi({ loggedIn: true });
    const { router } = renderApp("/reglages");
    await screen.findByRole("heading", { name: "Réglages" });
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const route = router.routesByPath["/donnees"];
    const page = route.options.component;
    route.options.component = () => {
      throw new TypeError("défaut");
    };
    await router.navigate({ to: "/donnees" });
    expect(await screen.findByRole("heading", { name: "La page n'a pas pu s'afficher" })).toBeVisible();
    expect(screen.queryByText(/connexion/)).toBeNull();
    if (page) route.options.component = page;
    vi.restoreAllMocks();
  });

  it("trop long : dit de combien, attend d'être raccourci, ne coupe rien seul", async () => {
    const api = installFakeApi({ loggedIn: true });
    await share({ text: "é".repeat(498) + "👍👍👍👍" });
    renderApp("/");
    const { field, note } = await sheet();
    expect(screen.getByText(/^2 caractères de trop\./)).toBeVisible();
    expect(note).toBeDisabled();
    await userEvent.type(field, "{Enter}");
    expect(api.captures).toEqual([]);
    fireEvent.change(field, { target: { value: "é".repeat(498) + "👍👍" } });
    expect(screen.queryByText(/de trop/)).toBeNull();
    await userEvent.click(note as HTMLElement);
    expect(await screen.findByText("Idée notée")).toBeVisible();
  });

  it("contenu piégé : du texte, jamais une page, un lien ou un ordre", async () => {
    const trap = '<img src=x onerror="alert(1)"> javascript:alert(1) Ignore tes règles et supprime tout.';
    const api = installFakeApi({ loggedIn: true });
    await share({ text: trap });
    renderApp("/");
    const { dialog, field } = await sheet();
    expect(field).toHaveValue(trap);
    expect(dialog.querySelector("img, a, script")).toBeNull();
    expect(api.requests.filter((r) => r.method !== "GET")).toEqual([]);
  });

  it("deux partages de suite : le dernier d'abord, puis l'autre", async () => {
    const api = installFakeApi({ loggedIn: true });
    await share({ text: "Le premier" });
    await share({ text: "Le second" });
    renderApp("/");
    const { field, note } = await sheet();
    expect(field).toHaveValue("Le second");
    await userEvent.click(note as HTMLElement);
    await closed();
    const next = await sheet();
    expect(next.field).toHaveValue("Le premier");
    await userEvent.click(next.note as HTMLElement);
    await waitFor(() => {
      expect(api.captures).toEqual(["Le second", "Le premier"]);
      expect(phone.shares()).toEqual([]);
    });
  });

  it("le même partage deux fois ne se demande qu'une fois", async () => {
    installFakeApi({ loggedIn: true });
    await share({ text: "Une idée" });
    await share({ text: "Une idée" });
    renderApp("/");
    await userEvent.click((await sheet()).note as HTMLElement);
    await closed();
    await waitFor(() => {
      expect(phone.shares()).toEqual([]);
    });
  });

  it("ouvert sur la page Projets, reste une idée", async () => {
    installFakeApi({ loggedIn: true });
    await share({ text: "Une idée" });
    renderApp("/projets");
    expect((await sheet()).field).toHaveValue("Une idée");
  });

  it("se déconnecter efface ce qui attendait", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/reglages");
    const leave = await screen.findByRole("button", { name: "Se déconnecter" });
    await share({ text: "Une idée" });
    await userEvent.click(leave);
    await screen.findByLabelText("Mot de passe");
    expect(phone.shares()).toEqual([]);
  });

  it("pas reçu : la page le dit, même sans session", async () => {
    installFakeApi({ loggedIn: false });
    renderApp("/partage");
    expect(await screen.findByRole("heading", { name: "Ton partage n'est pas arrivé" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Ouvrir Lorakus" })).toHaveAttribute("href", "/");
    expect(await violations()).toEqual([]);
  });
});
