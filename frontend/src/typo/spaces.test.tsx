/** Les espaces insécables : partout où un texte s'affiche, jamais dans les données ni dans le code. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Markdown } from "@/components/Markdown";

import { keepTogether } from "./spaces";

vi.unmock("@/typo/spaces");

const FROM_SERVER = "Créer un rappel : « Réviser », jeudi à 18:00 ?";
const SHOWN = "Créer un rappel\u00a0: «\u00a0Réviser\u00a0», jeudi à 18:00\u00a0?";

describe("espaces insécables", () => {
  it("tient ensemble les guillemets, la ponctuation double et les durées, rien d'autre", () => {
    expect(keepTogether(FROM_SERVER)).toBe(SHOWN);
    expect(keepTogether("Environ 1 h 30, puis 45 min.")).toBe("Environ 1\u00a0h\u00a030, puis 45\u00a0min.");
    expect(keepTogether("https://a.fr/?b=1 et 3 heures")).toBe("https://a.fr/?b=1 et 3 heures");
  });

  it("vaut pour tout texte affiché, même coupé en morceaux", () => {
    const title = "Réviser";
    render(
      <>
        <p data-testid="server">{FROM_SERVER}</p>
        <p data-testid="parts">Terminer « {title} » ?</p>
      </>,
    );
    expect(screen.getByTestId("server").textContent).toBe(SHOWN);
    expect(screen.getByTestId("parts").textContent).toBe("Terminer «\u00a0Réviser\u00a0»\u00a0?");
  });

  it("vaut dans une réponse, mais jamais dans son code", () => {
    const { container } = render(<Markdown text={"Voilà « ça » : `a ? b : c`\n\n```\nx ? y : z\n```"} />);
    expect(container.querySelector("p")?.textContent).toBe("Voilà «\u00a0ça\u00a0»\u00a0: a ? b : c");
    expect(container.querySelector("pre")?.textContent).toContain("x ? y : z");
  });

  it("ne touche ni une saisie ni un nom lu par un lecteur d'écran", () => {
    render(<textarea aria-label="Quoi ?" defaultValue="Lire « Dune » ?" />);
    expect(screen.getByLabelText("Quoi ?")).toHaveValue("Lire « Dune » ?");
  });
});
