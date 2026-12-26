import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { leaveTime, leaves } from "./pull";
import { Sheet, SheetFor } from "./sheet";

/** Le geste « retour » n'existe pas dans jsdom : le dernier veilleur posé répond, une fois. */
function fakeBack() {
  const open: { onclose: (() => void) | null }[] = [];
  vi.stubGlobal(
    "CloseWatcher",
    class {
      onclose: (() => void) | null = null;
      constructor() {
        open.push(this);
      }
      destroy() {
        const at = open.indexOf(this);
        if (at >= 0) open.splice(at, 1);
      }
    },
  );
  return {
    open,
    press: () => {
      act(() => open.pop()?.onclose?.());
    },
  };
}

function List({ keeps = false }: { keeps?: boolean }) {
  const [shown, setShown] = useState<string | null>(null);
  return (
    <>
      {["Lune", "Mars"].map((name) => (
        <button
          key={name}
          type="button"
          onClick={() => {
            setShown(name);
          }}
        >
          {name}
        </button>
      ))}
      <SheetFor
        value={shown}
        onClose={() => {
          setShown(null);
        }}
      >
        {(name) => <Content name={name} keeps={keeps} />}
      </SheetFor>
    </>
  );
}

function Content({ name, keeps }: { name: string; keeps: boolean }) {
  const [text, setText] = useState(name);
  return (
    <Sheet title={name} keeps={keeps}>
      <input
        aria-label="Nom"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
        }}
      />
    </Sheet>
  );
}

async function open(name = "Lune") {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name }));
  return { user, sheet: await screen.findByRole("dialog", { name }) };
}

const question = () => screen.findByRole("alertdialog", { name: "Fermer sans enregistrer ?" });
const closed = () =>
  waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("feuille", () => {
  it("part assez loin ou assez vite, jamais quand le doigt remonte", () => {
    expect(leaves(100, 0, 400)).toBe(false);
    expect(leaves(170, 0, 400)).toBe(true);
    expect(leaves(30, 0.6, 400)).toBe(true);
    expect(leaves(300, -0.4, 400)).toBe(false);
  });

  it("quitte le doigt à sa vitesse, entre 120 et 220 ms", () => {
    expect(leaveTime(200, 0, 400)).toBe(220);
    expect(leaveTime(100, 4, 400)).toBe(169); // 300 px à 4 px/ms, sur la courbe de la feuille
    expect(leaveTime(390, 5, 400)).toBe(120);
  });

  it("le geste « retour » ferme seulement la feuille du dessus", async () => {
    const back = fakeBack();
    render(<List />);
    await open();
    expect(back.open).toHaveLength(1);
    back.press();
    await closed();
    expect(back.open).toHaveLength(0);
  });

  it("un texte pas enregistré n'est jamais perdu sans question", async () => {
    const back = fakeBack();
    render(<List />);
    const { user, sheet } = await open();
    await user.type(within(sheet).getByLabelText("Nom"), " rousse");

    // Le geste, Échap et la croix posent la même question.
    back.press();
    await user.click(within(await question()).getByRole("button", { name: "Rester" }));
    await user.keyboard("{Escape}");
    await user.click(within(await question()).getByRole("button", { name: "Rester" }));
    await user.click(screen.getByRole("button", { name: "Fermer" }));
    // « Retour » sur la question : on reste.
    await question();
    back.press();
    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
    });
    expect(screen.getByLabelText("Nom")).toHaveValue("Lune rousse");

    back.press();
    await user.click(within(await question()).getByRole("button", { name: "Fermer" }));
    await closed();
  });

  it("un texte remis comme avant, ou gardé par la feuille, ne demande rien", async () => {
    const { unmount } = render(<List />);
    const { user, sheet } = await open();
    await user.type(within(sheet).getByLabelText("Nom"), "s{Backspace}");
    await user.keyboard("{Escape}");
    await closed();
    unmount();

    render(<List keeps />);
    const again = await open();
    await again.user.type(within(again.sheet).getByLabelText("Nom"), "s");
    await again.user.keyboard("{Escape}");
    await closed();
  });

  it("repart de zéro à la prochaine ouverture", async () => {
    render(<List keeps />);
    const { user, sheet } = await open();
    await user.type(within(sheet).getByLabelText("Nom"), "s");
    await user.keyboard("{Escape}");
    await closed();
    await open("Mars");
    expect(screen.getByLabelText("Nom")).toHaveValue("Mars");
    await user.keyboard("{Escape}");
    await closed();
    await open("Lune");
    expect(screen.getByLabelText("Nom")).toHaveValue("Lune");
  });
});
