import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

/*
 * Les couleurs du theme se lisent : 4,5:1 au moins (WCAG 2.2, AA) pour chaque texte sur chaque
 * fond ou il est pose. Lu dans styles.css, donc une couleur changee est verifiee ici.
 */
const css = readFileSync("src/styles.css", "utf8");
const [light = "", dark = ""] = css.split("@media (prefers-color-scheme: dark) {", 2);

function tokens(block: string): Map<string, string> {
  const end = block.indexOf("@theme");
  const found = (end < 0 ? block : block.slice(0, end)).matchAll(/--([\w-]+): (#[0-9a-f]{6});/g);
  return new Map([...found].map(([, name = "", hex = ""]) => [name, hex]));
}

function luminance(hex: string): number {
  const channel = (start: number) => {
    const value = Number.parseInt(hex.slice(start, start + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

function contrast(a: string, b: string): number {
  const [low = 0, high = 0] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
}

const GROUNDS = ["background", "surface", "raised", "hover"];
const PAIRS: [text: string, grounds: string[]][] = [
  ["ink", [...GROUNDS, "accent-soft"]],
  ["ink-muted", GROUNDS],
  ["ink-faint", GROUNDS],
  ["accent", [...GROUNDS, "accent-soft"]],
  ["accent-ink", ["accent"]],
  ["danger", [...GROUNDS, "danger-soft"]],
  ["background", ["danger"]],
  ["notice", ["notice-soft"]],
  ["kind-ink", ["homework", "project", "idea", "revision"]],
];

// Les couleurs des types ne sont ecrites qu'une fois : le theme sombre les garde.
describe.each([
  ["clair", tokens(light)],
  ["sombre", new Map([...tokens(light), ...tokens(dark)])],
])("thème %s", (_, theme) => {
  it.each(PAIRS)("%s se lit sur ses fonds", (text, grounds) => {
    for (const ground of grounds) {
      const pair = [theme.get(text), theme.get(ground)];
      expect(pair, `${text} et ${ground}`).not.toContain(undefined);
      expect(contrast(pair[0] ?? "", pair[1] ?? ""), `${text} sur ${ground}`).toBeGreaterThanOrEqual(4.5);
    }
  });
});
