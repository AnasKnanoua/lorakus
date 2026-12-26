/**
 * Dictée (PR 63), contre le faux backend et un faux micro : le texte entendu arrive dans le
 * champ sans être envoyé, le micro est coupé après chaque enregistrement, refus lisibles,
 * bouton absent quand la dictée ou le micro manquent, deux minutes au plus.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { installFakeApi } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

let supported = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
let stoppedTracks = 0;
let recorders: FakeRecorder[] = [];

class FakeRecorder {
  static isTypeSupported(type: string) {
    return supported.includes(type);
  }
  state: "inactive" | "recording" = "inactive";
  mimeType: string;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;

  constructor(_stream: MediaStream, options?: { mimeType?: string }) {
    this.mimeType = options?.mimeType ?? "audio/webm";
    recorders.push(this);
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["voix ".repeat(400)], { type: this.mimeType }) });
    this.onstop?.();
  }
}

function microphone(refusal?: string) {
  const getUserMedia = vi.fn(() =>
    refusal === undefined
      ? Promise.resolve({
          getTracks: () => [
            {
              stop: () => {
                stoppedTracks += 1;
              },
            },
          ],
        } as unknown as MediaStream)
      : Promise.reject(new DOMException("refus", refusal)),
  );
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } });
  return getUserMedia;
}

beforeEach(() => {
  supported = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
  stoppedTracks = 0;
  recorders = [];
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  microphone();
});

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "mediaDevices");
});

async function chatField() {
  renderApp("/nouvelle");
  return screen.findByLabelText<HTMLTextAreaElement>("Message à Lorakus");
}

describe("dicter dans le chat", () => {
  it("place le texte entendu dans le champ sans l'envoyer, et coupe le micro", async () => {
    const api = installFakeApi({ loggedIn: true, transcripts: ["Rappelle-moi le TP de CSEC 504 jeudi."] });
    const user = userEvent.setup();
    const field = await chatField();

    await user.click(await screen.findByRole("button", { name: "Dicter" }));
    const stop = await screen.findByRole("button", { name: "Arrêter la dictée (0:00)" });
    expect(stop).toHaveAttribute("aria-pressed", "true");
    await user.click(stop);

    await waitFor(() => {
      expect(field).toHaveValue("Rappelle-moi le TP de CSEC 504 jeudi.");
    });
    expect(api.dictations).toEqual([{ type: "audio/webm;codecs=opus", size: 2000 }]);
    expect(stoppedTracks).toBe(1);
    expect(api.requests.filter((r) => r.method === "POST" && r.path.startsWith("/api/v1/assistant"))).toEqual([]);
    expect(field).toHaveFocus();
    expect(await screen.findByRole("button", { name: "Dicter" })).toBeEnabled();
  });

  it("un seul bouton : le micro, puis l'envoi dès qu'il y a du texte, jamais pendant une dictée", async () => {
    installFakeApi({ loggedIn: true, transcripts: ["Bonjour"] });
    const user = userEvent.setup();
    const field = await chatField();
    const send = () => screen.queryByRole("button", { name: "Envoyer" });
    const mic = await screen.findByRole("button", { name: "Dicter" });
    expect(send()).toBeNull();

    await user.type(field, "Un");
    expect(send()).toBeEnabled();
    expect(mic).toBeVisible();
    // Le dernier à droite est l'envoi.
    expect(mic.compareDocumentPosition(send() as HTMLElement)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    await user.clear(field);
    expect(send()).toBeNull();

    // Écrire pendant qu'on parle ne met pas l'envoi sous le doigt qui va arrêter, et ne coupe rien.
    await user.click(mic);
    const stop = await screen.findByRole("button", { name: /Arrêter la dictée/ });
    await user.type(field, "Vite :");
    expect(send()).toBeNull();
    await user.click(stop);
    await waitFor(() => {
      expect(field).toHaveValue("Vite : Bonjour");
    });
    expect(send()).toBeEnabled();
  });

  it("ajoute la dictée à ce qui est déjà écrit", async () => {
    installFakeApi({ loggedIn: true, transcripts: ["pour jeudi"] });
    const user = userEvent.setup();
    const field = await chatField();
    await user.type(field, "Ajoute le devoir de CSEC 504 ");

    await user.click(await screen.findByRole("button", { name: "Dicter" }));
    await user.click(await screen.findByRole("button", { name: /Arrêter la dictée/ }));

    await waitFor(() => {
      expect(field).toHaveValue("Ajoute le devoir de CSEC 504 pour jeudi");
    });
  });

  it("dit pourquoi le micro ne démarre pas, sans rien envoyer", async () => {
    const api = installFakeApi({ loggedIn: true });
    microphone("NotAllowedError");
    const user = userEvent.setup();
    await chatField();

    await user.click(await screen.findByRole("button", { name: "Dicter" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Lorakus n'a pas accès au micro");
    expect(api.dictations).toEqual([]);
  });

  it("montre le refus du serveur et laisse le champ tel quel", async () => {
    installFakeApi({
      loggedIn: true,
      transcripts: [{ status: 422, detail: "Je n'ai rien entendu. Réessaie en parlant plus près du micro." }],
    });
    const user = userEvent.setup();
    const field = await chatField();
    await user.type(field, "Bonjour");

    await user.click(await screen.findByRole("button", { name: "Dicter" }));
    await user.click(await screen.findByRole("button", { name: /Arrêter la dictée/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Je n'ai rien entendu");
    expect(field).toHaveValue("Bonjour");
    // Un nouvel essai efface l'ancien message.
    await user.click(screen.getByRole("button", { name: "Dicter" }));
    await waitFor(() => {
      expect(screen.queryByRole("alert")).toBeNull();
    });
  });

  it("enregistre en AAC sur Safari", async () => {
    const api = installFakeApi({ loggedIn: true });
    supported = ["audio/mp4"];
    const user = userEvent.setup();
    await chatField();

    await user.click(await screen.findByRole("button", { name: "Dicter" }));
    await user.click(await screen.findByRole("button", { name: /Arrêter la dictée/ }));

    await waitFor(() => {
      expect(api.dictations.map((d) => d.type)).toEqual(["audio/mp4"]);
    });
  });

  it("s'arrête seul à la durée maximale et envoie", async () => {
    const api = installFakeApi({ loggedIn: true, speechMaxSeconds: 1, transcripts: ["Assez long"] });
    const user = userEvent.setup();
    const field = await chatField();

    await user.click(await screen.findByRole("button", { name: "Dicter" }));

    await waitFor(
      () => {
        expect(field).toHaveValue("Assez long");
      },
      { timeout: 3000 },
    );
    expect(api.dictations).toHaveLength(1);
    expect(recorders[0]?.state).toBe("inactive");
  });

  it.each([
    ["la dictée est indisponible", () => installFakeApi({ loggedIn: true, speechAvailable: false })],
    [
      "le navigateur ne sait pas enregistrer",
      () => {
        vi.stubGlobal("MediaRecorder", undefined);
        return installFakeApi({ loggedIn: true });
      },
    ],
  ])("pas de micro quand %s", async (_why, install) => {
    install();
    renderApp("/nouvelle");
    await screen.findByLabelText("Message à Lorakus");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("button", { name: "Dicter" })).toBeNull();
  });
});

describe("dicter une idée", () => {
  it("dicte, relit, puis note avec Entrée", async () => {
    const api = installFakeApi({ loggedIn: true, transcripts: ["Une appli pour réviser"] });
    const user = userEvent.setup();
    renderApp("/today");
    await user.click(await screen.findByRole("button", { name: "Noter" }));
    const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });

    await user.click(await within(dialog).findByRole("button", { name: "Dicter" }));
    expect(within(dialog).queryByRole("button", { name: "Noter" })).toBeNull();
    await user.click(await within(dialog).findByRole("button", { name: /Arrêter la dictée/ }));
    const field = within(dialog).getByLabelText("Quelle idée ?");
    await waitFor(() => {
      expect(field).toHaveValue("Une appli pour réviser");
    });
    expect(within(dialog).getByRole("button", { name: "Noter" })).toBeEnabled();
    expect(api.captures).toEqual([]); // rien n'est noté avant Entrée
    await user.type(field, "{Enter}");

    expect(await screen.findByText("Idée notée")).toBeVisible();
    expect(api.captures).toEqual(["Une appli pour réviser"]);
  });

  it("fermer la fenêtre pendant l'enregistrement coupe le micro et n'envoie rien", async () => {
    const api = installFakeApi({ loggedIn: true });
    const user = userEvent.setup();
    renderApp("/today");
    await user.click(await screen.findByRole("button", { name: "Noter" }));
    const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });
    await user.click(await within(dialog).findByRole("button", { name: "Dicter" }));
    await within(dialog).findByRole("button", { name: /Arrêter la dictée/ });

    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(stoppedTracks).toBe(1);
    expect(api.dictations).toEqual([]);
  });

  it("reste accessible pendant l'enregistrement", async () => {
    installFakeApi({ loggedIn: true });
    const user = userEvent.setup();
    renderApp("/today");
    await user.click(await screen.findByRole("button", { name: "Noter" }));
    const dialog = await screen.findByRole("dialog", { name: "Noter une idée" });
    await user.click(await within(dialog).findByRole("button", { name: "Dicter" }));
    await within(dialog).findByRole("button", { name: /Arrêter la dictée/ });

    const results = await axe.run(dialog);
    expect(results.violations).toEqual([]);
  });
});
