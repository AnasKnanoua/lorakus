import { describe, expect, it } from "vitest";

import { moveBetween } from "./navigation";

describe("mouvement entre deux pages", () => {
  it.each([
    ["/", "/projets", "enter"],
    ["/projets", "/projets/p1", "enter"],
    ["/projets/p1", "/projets", "back"],
    ["/projets/p1", "/", "back"],
    ["/academic", "/", "back"],
    // La barre du bas : rien, même depuis une page profonde.
    ["/", "/today", null],
    ["/today", "/", null],
    ["/academic", "/today", null],
    ["/projets/p1", "/nouvelle", null],
    // Discuter : le champ, les conversations d'avant, puis l'une d'elles.
    ["/nouvelle", "/discussions", "enter"],
    ["/discussions", "/c/c1", "enter"],
    ["/c/c1", "/discussions", "back"],
    ["/c/c1", "/nouvelle", "back"],
    ["/nouvelle", "/c/c1", "compose"],
  ])("%s → %s : %s", (from, to, move) => {
    expect(moveBetween(from, to)).toBe(move);
  });

  it("le retour du téléphone refait le trajet à l'envers", () => {
    expect(moveBetween("/projets", "/", true)).toBe("back");
    expect(moveBetween("/", "/projets", true)).toBe("enter");
    expect(moveBetween("/today", "/academic", true)).toBeNull();
  });
});
