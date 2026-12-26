/** Le calendrier du mois : semaine qui commence lundi, hauteur fixe, bornes, clavier. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Calendar } from "./calendar";

const TODAY = "2026-11-18";
const day = (name: string) => screen.getByRole("button", { name: new RegExp(`^${name}`) });

describe("calendrier", () => {
  it("place le 1er sous son jour, et garde six semaines quel que soit le mois", async () => {
    render(<Calendar value={null} today={TODAY} onPick={vi.fn()} />);
    const grid = screen.getByRole("group", { name: "Jours" });
    expect(grid.children).toHaveLength(42);
    expect([...grid.children].indexOf(day("dimanche 1 novembre"))).toBe(6);
    expect(day("mercredi 18 novembre")).toHaveAttribute("aria-current", "date");
    await userEvent.setup().click(screen.getByRole("button", { name: "Mois suivant" }));
    expect(screen.getByText("décembre 2026")).toBeVisible();
    expect(grid.children).toHaveLength(42);
    expect([...grid.children].indexOf(day("mardi 1 décembre"))).toBe(1);
  });

  it("ne va pas avant le premier jour possible", async () => {
    const onPick = vi.fn();
    render(<Calendar value={null} today={TODAY} min={TODAY} onPick={onPick} />);
    const user = userEvent.setup();
    expect(screen.getByRole("button", { name: "Mois précédent" })).toBeDisabled();
    await user.click(day("mardi 17 novembre"));
    expect(onPick).not.toHaveBeenCalled();
    await user.click(day("mercredi 18 novembre"));
    expect(onPick).toHaveBeenCalledWith(TODAY);
  });

  it("au clavier : un seul arrêt, les flèches passent d'un mois à l'autre, Entrée choisit", async () => {
    const onPick = vi.fn();
    render(<Calendar value="2026-11-27" today={TODAY} min={TODAY} onPick={onPick} />);
    const user = userEvent.setup();
    await user.tab(); // « Mois suivant » : le précédent est éteint
    await user.tab();
    expect(day("vendredi 27 novembre")).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(day("vendredi 4 décembre")).toHaveFocus();
    await user.keyboard("{ArrowLeft}{Enter}");
    expect(onPick).toHaveBeenCalledWith("2026-12-03");
  });
});
