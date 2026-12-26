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
    ["/projets/p1", "/discussions", null],
  ])("%s → %s : %s", (from, to, move) => {
    expect(moveBetween(from, to)).toBe(move);
  });

  it("le retour du téléphone refait le trajet à l'envers", () => {
    expect(moveBetween("/projets", "/", true)).toBe("back");
    expect(moveBetween("/", "/projets", true)).toBe("enter");
    expect(moveBetween("/today", "/academic", true)).toBeNull();
  });
});
