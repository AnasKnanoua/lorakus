import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MessageList } from "./MessageList";

let resized: () => void = () => undefined;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe = () => undefined;
      disconnect = () => undefined;
    },
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function wait(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe("le bout du fil", () => {
  it("ne répond pas pendant que le fil change de hauteur, puis répond de nouveau", () => {
    render(
      <MessageList busy={false} after={<a href="/nouvelle">Nouvelle conversation</a>}>
        <p>Bonjour</p>
      </MessageList>,
    );
    const end = screen.getByRole("link", { name: "Nouvelle conversation" }).parentElement;
    expect(end?.style.pointerEvents).toBe("");

    act(resized); // une carte validée vient de perdre ses boutons
    expect(end?.style.pointerEvents).toBe("none");
    wait(400);
    act(resized); // et le fil bouge encore : l'attente repart
    wait(400);
    expect(end?.style.pointerEvents).toBe("none");
    wait(100);
    expect(end?.style.pointerEvents).toBe("");
  });
});
