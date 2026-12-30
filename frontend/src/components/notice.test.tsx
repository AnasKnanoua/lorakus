/** Le mot bref et son « Annuler » (D-AH) : combien de temps il reste, ce qui le retient, et ses échecs. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, RefusedError } from "@/api/client";

import { Notice, NoticeProvider, useNotice, useNoticeHost, type Said } from "./Notice";

const place = vi.hoisted(() => ({ path: "/today" }));
vi.mock("@tanstack/react-router", () => ({
  useRouterState: ({ select }: { select: (state: unknown) => unknown }) => select({ location: { pathname: place.path } }),
}));

function Host({ said }: { said: Said }) {
  const host = useNoticeHost();
  return (
    <NoticeProvider value={host.say}>
      <Say said={said} />
      <Notice host={host} />
    </NoticeProvider>
  );
}
function Say({ said }: { said: Said }) {
  const say = useNotice();
  return (
    <button
      onClick={() => {
        say(said);
      }}
    >
      Terminer
    </button>
  );
}

/** En deux temps : la sortie ne se programme qu'une fois l'affichage à jour. */
const wait = async (ms: number) => {
  await act(() => vi.advanceTimersByTimeAsync(Math.max(0, ms - 200)));
  await act(() => vi.advanceTimersByTimeAsync(Math.min(ms, 200)));
};
/** jsdom ne connaît pas `:focus-visible` : vrai ici pour ce qui a le focus. */
function byKeyboard() {
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector) {
    return selector === ":focus-visible" ? this === document.activeElement : [...document.querySelectorAll(selector)].includes(this);
  });
}
const undoButton = () => screen.queryByRole("button", { name: "Annuler" });
function show(said: Said) {
  const view = render(<Host said={said} />);
  fireEvent.click(screen.getByRole("button", { name: "Terminer" }));
  return view;
}

beforeEach(() => {
  vi.useFakeTimers();
  place.path = "/today";
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("le mot bref", () => {
  it("part vite ; avec « Annuler », il laisse six secondes", async () => {
    const { unmount } = show({ text: "Idée notée" });
    await wait(2400);
    expect(screen.getByText("Idée notée").parentElement).toHaveAttribute("data-state", "closed");
    await wait(200);
    expect(screen.queryByText("Idée notée")).toBeNull();
    unmount();

    show({ text: "Terminé : Rapport", undo: () => Promise.resolve() });
    await wait(5900);
    expect(undoButton()).toBeVisible();
    await wait(400);
    expect(undoButton()).toBeNull();
  });

  it("s'annonce dans une zone déjà là", () => {
    const { container } = render(<Host said={{ text: "Idée notée" }} />);
    const zone = container.querySelector("[aria-live=polite]");
    expect(zone).toBeEmptyDOMElement();
    fireEvent.click(screen.getByRole("button", { name: "Terminer" }));
    expect(zone).toHaveTextContent("Idée notée");
  });

  it("attend tant que la souris est dessus, jamais pour un doigt", async () => {
    show({ text: "Terminé : Rapport", undo: () => Promise.resolve() });
    const toast = screen.getByText("Terminé : Rapport");
    fireEvent.pointerEnter(toast, { pointerType: "mouse" });
    await wait(20_000);
    expect(undoButton()).toBeVisible();
    fireEvent.pointerLeave(toast, { pointerType: "mouse" });
    await wait(6400);
    expect(undoButton()).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Terminer" }));
    fireEvent.pointerEnter(screen.getByText("Terminé : Rapport"), { pointerType: "touch" });
    await wait(6400);
    expect(undoButton()).toBeNull();
  });

  it("au clavier, « Annuler » prend le focus et attend", async () => {
    byKeyboard();
    render(<Host said={{ text: "Terminé : Rapport", undo: () => Promise.resolve() }} />);
    const end = screen.getByRole("button", { name: "Terminer" });
    fireEvent.keyDown(end, { key: "Enter" });
    fireEvent.click(end); // sans focus : « Terminer » était désactivé pendant l'envoi
    expect(undoButton()).toHaveFocus();
    await wait(20_000);
    expect(undoButton()).toBeVisible();
    // Entrée restée enfoncée depuis « Terminer » n'annule rien.
    expect(fireEvent.keyDown(screen.getByRole("button", { name: "Annuler" }), { key: "Enter", repeat: true })).toBe(false);
    end.focus();
    await wait(6400);
    expect(undoButton()).toBeNull();
  });

  it("n'annule qu'une fois, et le dit une fois fait", async () => {
    let answer = () => {};
    const undo = vi.fn(() => new Promise<void>((resolve) => (answer = resolve)));
    show({ text: "Terminé : Rapport", undo, undone: "Rouvert." });
    const button = screen.getByRole("button", { name: "Annuler" });
    fireEvent.click(button);
    fireEvent.click(button);
    await wait(20_000); // une réponse lente ne fait pas partir le message
    expect(button).toBeVisible();
    answer();
    await wait(0);
    expect(screen.getByText("Rouvert.")).toBeVisible();
    expect(undo).toHaveBeenCalledOnce();
  });

  it("après une panne, laisse réessayer ; après un refus, dit la phrase du serveur", async () => {
    const undo = vi
      .fn<() => Promise<void>>()
      .mockRejectedValueOnce(new ApiError(503, undefined))
      .mockRejectedValueOnce(new RefusedError("Cette tâche est déjà à faire."));
    show({ text: "Terminé : Rapport", undo });
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await wait(0);
    expect(screen.getByText("Ça n'a pas marché. Réessaie.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await wait(0);
    expect(screen.getByText("Cette tâche est déjà à faire.")).toBeVisible();
    expect(undoButton()).toBeNull();
    await wait(5900); // le temps de la lire
    expect(screen.getByText("Cette tâche est déjà à faire.")).toBeVisible();
  });

  it("n'est jamais sur le champ d'une conversation, et n'y revient pas ensuite", () => {
    const said = { text: "Terminé : Rapport", undo: () => Promise.resolve() };
    const { rerender } = show(said);
    place.path = "/c/1";
    rerender(<Host said={said} />);
    expect(undoButton()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Terminer" })); // la réponse arrive après le départ
    expect(undoButton()).toBeNull();
    place.path = "/today";
    rerender(<Host said={said} />);
    expect(undoButton()).toBeNull();
  });
});
