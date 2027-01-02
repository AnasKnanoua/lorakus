/**
 * Plusieurs changements dans une reponse : une seule liste, un seul clic (PR 64c).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { installFakeApi, type FakeAction, type FakeState } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

afterEach(() => {
  vi.unstubAllGlobals();
});

function line(id: string, summary: string, overrides: Partial<FakeAction> = {}): FakeAction {
  return {
    kind: "card",
    tool: "assistant.add_task",
    confirmation_id: id,
    risk: "write",
    groupable: true,
    summary,
    expires_at: "2099-01-01T00:00:00Z",
    status: "pending",
    ...overrides,
  };
}

const THREE = [
  line("due", "Changer l'échéance : « Exposé », lundi 30 novembre"),
  line("done", "Terminer : « TP réseaux »"),
  line("bread", "Ajouter : « Acheter du pain »"),
];
const DELETE = line("delete", "Supprimer la tâche : « Vieux TP »", {
  tool: "assistant.delete_task",
  risk: "sensitive",
  groupable: false,
});

async function ask(actions: FakeAction[], state: Partial<FakeState> = {}) {
  const api = installFakeApi({
    loggedIn: true,
    nextReply: { chunks: ["Voici les changements."], status: "ok", actions },
    ...state,
  });
  renderApp("/nouvelle");
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Message à Lorakus"), "Décale l'exposé, le TP est fini");
  await user.click(screen.getByRole("button", { name: "Envoyer" }));
  return { api, user };
}

/** La liste, une fois la reponse enregistree : ses boutons repondent. */
async function ready(): Promise<HTMLElement> {
  await waitFor(() => {
    const group = screen.getByRole("region", { name: "Changements à confirmer" });
    expect(within(group).getByRole("button", { name: /refuser$/i })).toBeEnabled();
  });
  return screen.getByRole("region", { name: "Changements à confirmer" });
}

const box = (group: HTMLElement, name: RegExp) => within(group).getByRole("checkbox", { name });
const press = (group: HTMLElement, name: string) => within(group).getByRole("button", { name });
const sent = (api: FakeState) => api.requests.filter((r) => r.path.startsWith("/api/v1/tools/")).map((r) => [r.path, r.body]);
const DECIDE = "/api/v1/tools/confirmations/decide";

describe("plusieurs changements dans une réponse", () => {
  it("chaque ligne expire à son heure : un ajout dicté survit à une modification (D-AR)", async () => {
    await ask([
      line("due", "Changer l'échéance : « Exposé »", { expires_at: "2020-01-01T00:00:00Z" }),
      line("dm", "Ajouter un devoir : « DM 3 »", { label: "Maths : DM 3" }),
    ]);
    const group = await ready();
    expect(await within(group).findByText(/^Expiré/)).toBeVisible();
    expect(within(group).getAllByRole("checkbox")).toHaveLength(1);
    await userEvent.setup().click(press(group, "Refuser"));
    expect(await within(group).findByText("Refusé : rien n'est noté pour « Maths : DM 3 »")).toBeVisible();
  });

  it("une carte remplacée le dit et n'a plus de bouton", async () => {
    await ask([line("dm", "Ajouter un devoir : « DM 3 »", { status: "replaced" })]);
    const card = await screen.findByRole("region", { name: "Action à confirmer" });
    expect(await within(card).findByText("Remplacée par une carte plus récente : voir Ma journée")).toBeVisible();
    expect(within(card).queryByRole("button")).toBeNull();
  });

  it("une seule liste, tout coché, et le bouton dit combien partent", async () => {
    const { api } = await ask(THREE);
    const group = await ready();

    const boxes = within(group).getAllByRole("checkbox");
    expect(boxes.map((b) => b.textContent.trim())).toEqual(THREE.map((a) => a.summary));
    for (const b of boxes) expect(b).toBeChecked();
    expect(press(group, "Valider 3 changements")).toBeEnabled();
    expect(screen.queryByRole("region", { name: "Action à confirmer" })).toBeNull();
    expect(sent(api)).toEqual([]);
  });

  it("« Projets qui dorment » se lit une fois, pas sur chaque projet proposé", async () => {
    const asleep = "Projets qui dorment : Blog";
    await ask([
      line("one", `Créer un projet : « Recettes »\n${asleep}`),
      line("two", `Créer un projet : « Échecs »\n${asleep}`),
      line("three", "Ajouter un devoir : « Devoir »\nÉchéance : à préciser"),
      line("four", "Ajouter un devoir : « Devoir 2 »\nÉchéance : à préciser"),
    ]);
    const boxes = within(await ready()).getAllByRole("checkbox");
    expect(boxes.map((b) => b.textContent.trim())).toEqual([
      `Créer un projet : « Recettes » ${asleep}`,
      "Créer un projet : « Échecs »",
      "Ajouter un devoir : « Devoir » Échéance : à préciser",
      "Ajouter un devoir : « Devoir 2 » Échéance : à préciser", // rien d'autre n'est retiré
    ]);
  });

  it("une ligne décochée est refusée, les autres sont faites, et chacune dit son résultat", async () => {
    const { api, user } = await ask(THREE);
    const group = await ready();

    await user.click(box(group, /TP réseaux/));
    expect(box(group, /TP réseaux/)).not.toBeChecked();
    await user.click(press(group, "Valider 2 changements"));

    await waitFor(() => {
      expect(within(group).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
        "Changer l'échéance : « Exposé », lundi 30 novembre Confirmé",
        "Terminer : « TP réseaux » Refusé",
        "Ajouter : « Acheter du pain » Confirmé",
      ]);
    });
    expect(sent(api)).toEqual([[DECIDE, { confirm: ["due", "bread"], refuse: ["done"] }]]);
    expect(within(group).getByRole("status")).toHaveTextContent("2 confirmés, 1 refusé");
    expect(within(group).queryAllByRole("button")).toEqual([]);
  });

  it("recocher une ligne la garde ; tout décocher ne laisse rien à valider", async () => {
    const { user } = await ask(THREE.slice(0, 2));
    const group = await ready();

    await user.click(box(group, /Exposé/));
    expect(press(group, "Valider 1 changement")).toBeEnabled();
    await user.click(box(group, /TP réseaux/));
    expect(press(group, "Rien à valider")).toBeDisabled();
    await user.click(box(group, /Exposé/));
    expect(press(group, "Valider 1 changement")).toBeEnabled();
  });

  it("« Tout refuser » refuse aussi les lignes cochées", async () => {
    const { api, user } = await ask(THREE);
    await user.click(press(await ready(), "Tout refuser"));

    await waitFor(() => {
      expect([...api.cards.values()].map((c) => c.status)).toEqual(["cancelled", "cancelled", "cancelled"]);
    });
    expect(sent(api)).toEqual([[DECIDE, { confirm: [], refuse: ["due", "done", "bread"] }]]);
  });

  it("une ligne en échec dit pourquoi et se retente seule", async () => {
    const why = "L'action a échoué. Réessaie dans un instant.";
    const { api, user } = await ask(THREE, { failingCards: new Map([["done", why]]) });
    const group = await ready();
    await user.click(press(group, "Valider 3 changements"));

    expect(await within(group).findByText(why)).toBeVisible();
    expect(within(group).getByRole("status")).toHaveTextContent("2 confirmés, 1 échec");
    expect(within(group).getAllByRole("checkbox")).toHaveLength(1);

    api.failingCards.clear();
    await waitFor(() => {
      expect(press(group, "Valider 1 changement")).toBeEnabled();
    });
    expect(press(group, "Refuser")).toBeEnabled();
    await user.click(press(group, "Valider 1 changement"));
    await waitFor(() => {
      expect(within(group).getByRole("status")).toHaveTextContent("3 confirmés");
    });
    expect(within(group).queryByText(why)).toBeNull();
    expect(sent(api)[1]).toEqual([DECIDE, { confirm: ["done"], refuse: [] }]);
  });

  it("une suppression n'est jamais dans la liste : elle garde sa carte", async () => {
    const { api, user } = await ask([...THREE.slice(0, 1), DELETE, ...THREE.slice(1)]);
    const group = await ready();
    expect(within(group).getAllByRole("checkbox")).toHaveLength(3);
    expect(group).not.toHaveTextContent("Vieux TP");
    await user.click(press(group, "Valider 3 changements"));
    await waitFor(() => {
      expect(api.cards.get("bread")?.status).toBe("confirmed");
    });

    expect(api.cards.get("delete")?.status).toBe("pending");
    const alone = screen.getByRole("region", { name: "Action définitive à confirmer" });
    await user.click(within(alone).getByRole("button", { name: "Confirmer" }));
    await waitFor(() => {
      expect(api.cards.get("delete")?.status).toBe("confirmed");
    });
  });

  it("un seul changement à valider garde sa carte, même à côté d'une suppression", async () => {
    await ask([...THREE.slice(0, 1), DELETE]);
    expect(await screen.findByRole("region", { name: "Action à confirmer" })).toHaveTextContent("Exposé");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("rien ne part avant la fin de la réponse : une ligne peut encore s'ajouter", async () => {
    let release: () => void = () => undefined;
    const holdReply = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { api, user } = await ask(THREE, { holdReply });
    const group = await screen.findByRole("region", { name: "Changements à confirmer" });
    expect(press(group, "Valider 3 changements")).toBeDisabled();
    expect(press(group, "Tout refuser")).toBeDisabled();
    expect(box(group, /Exposé/)).toBeDisabled();
    release();
    await user.click(press(await ready(), "Valider 3 changements"));
    await waitFor(() => {
      expect(api.cards.get("bread")?.status).toBe("confirmed");
    });
  });

  it("une suppression non plus : la liste peut encore la déplacer sous le doigt", async () => {
    await ask([DELETE, ...THREE.slice(0, 1)], { holdReply: new Promise(() => undefined) });
    const alone = await screen.findByRole("region", { name: "Action définitive à confirmer" });
    expect(press(alone, "Confirmer")).toBeDisabled();
    expect(press(alone, "Refuser")).toBeDisabled();
  });

  it("quitter la conversation et revenir ne recoche rien", async () => {
    const { user } = await ask(THREE);
    await user.click(box(await ready(), /pain/));
    const link = (name: string | RegExp) => screen.getAllByRole("link", { name })[0] as HTMLElement;
    await user.click(link("Ma journée"));
    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Changements à confirmer" })).toBeNull();
    });
    await user.click(link(/^Décale l'exposé/));
    const group = await ready();
    expect(box(group, /pain/)).not.toBeChecked();
    expect(press(group, "Valider 2 changements")).toBeEnabled();
  });

  it("réponse perdue en route : la conversation relue dit ce qui a été fait", async () => {
    const { user } = await ask(THREE);
    const group = await ready();
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: Request) => {
      const response = await real(input);
      if (input.url.endsWith("/decide")) throw new TypeError("réseau");
      return response;
    });
    await user.click(press(group, "Valider 3 changements"));
    await waitFor(() => {
      expect(within(group).getAllByText("Confirmé")).toHaveLength(3);
    });
  });

  it("réponse finie mais relecture ratée : l'écran le dit, au lieu de l'effacer sans un mot", async () => {
    const { user } = await ask(THREE);
    await ready();
    const real = globalThis.fetch;
    let sent = false;
    vi.stubGlobal("fetch", (input: Request) => {
      if (input.method === "POST" && input.url.includes("/messages")) {
        sent = true;
        return real(input);
      }
      if (sent && /conversations\/[^/]+$/.test(input.url)) {
        return Promise.resolve(new Response("{}", { status: 429 }));
      }
      return real(input);
    });
    await user.type(screen.getByLabelText("Message à Lorakus"), "Et demain ?");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(await screen.findByText(/La réponse n'est pas arrivée/)).toBeInTheDocument();
  });

  it("une relecture ratée ne cache pas la liste déjà affichée", async () => {
    const { user } = await ask(THREE);
    const group = await ready();
    let reads = 0;
    vi.stubGlobal("fetch", (input: Request) => {
      if (input.url.endsWith("/decide")) return Promise.reject(new TypeError("réseau"));
      reads += 1;
      return Promise.resolve(new Response("{}", { status: 429 })); // reponse definitive : aucun nouvel essai
    });
    await user.click(press(group, "Valider 3 changements"));
    await waitFor(() => {
      expect(reads).toBeGreaterThan(0);
    });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(group).toBeInTheDocument();
    expect(screen.queryByText("Conversation introuvable")).toBeNull();
  });

  it("sans réseau, rien n'est perdu : les choix restent et se renvoient", async () => {
    const { api, user } = await ask(THREE);
    const group = await ready();
    await user.click(box(group, /pain/));
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("réseau")));
    await user.click(press(group, "Valider 2 changements"));
    expect(await within(group).findByRole("alert")).toHaveTextContent("Vérifie ta connexion");
    expect(box(group, /pain/)).not.toBeChecked();

    vi.stubGlobal("fetch", real);
    await user.click(press(group, "Valider 2 changements"));
    await waitFor(() => {
      expect(within(group).getByRole("status")).toHaveTextContent("2 confirmés, 1 refusé");
    });
    expect(within(group).queryByRole("alert")).toBeNull();
    expect(api.cards.get("bread")?.status).toBe("cancelled");
  });

  it("une liste expirée ne se valide plus", async () => {
    const old = { expires_at: "2020-01-01T00:00:00Z" };
    await ask([line("due", "Changer l'échéance : « Exposé »", old), line("old", "Ajouter : « Lait »", old)]);
    const group = await screen.findByRole("region", { name: "Changements à confirmer" });
    await waitFor(() => {
      expect(within(group).getAllByText(/^Expiré/)).toHaveLength(2);
    });
    expect(within(group).queryAllByRole("button")).toEqual([]);
  });

  it("affiche le texte brut, et n'a pas de défaut d'accessibilité détectable", async () => {
    await ask([line("a", "Retenir : « **gras** <b>html</b> »"), ...THREE.slice(1)]);
    const group = await ready();
    expect(group).toHaveTextContent("**gras** <b>html</b>");
    expect(group.querySelector("b, strong")).toBeNull();
    const results = await axe.run(group, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
