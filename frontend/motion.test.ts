import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

/*
 * « Reduire les animations » ne doit rien laisser invisible. Le reglage remplace le nom des animations,
 * pas leur nombre : un nom en trop reprend la duree et le remplissage du premier, et un fondu de sortie
 * en trop laisse le texte a l'opacite 0. jsdom ne joue pas les animations : on lit styles.css.
 */
const css = readFileSync("src/styles.css", "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const [normal = "", reduced = ""] = css.split("@media (prefers-reduced-motion: reduce) {", 2);

/** Les noms d'une liste CSS, sans couper dans les parentheses de `cubic-bezier(…)`. */
const items = (list: string) => list.split(/,(?![^(]*\))/).map((item) => item.trim());

/** Les animations d'une classe, sans le reglage : `--animate-x` du theme, ou sa propre regle. */
function animations(name: string): string[] {
  const list =
    new RegExp(`--${name}:([^;]+);`).exec(normal)?.[1] ??
    new RegExp(`\\.${name} \\{[^}]*?\\banimation:([^;]+);`).exec(normal)?.[1];
  return list ? items(list) : [];
}

const replaced = [...reduced.matchAll(/([^{}]+)\{[^{}]*?animation-name:([^;]+);/g)].flatMap(([, selectors = "", names = ""]) =>
  selectors
    .split(",")
    .map((selector) => /^\.([\w-]+)$/.exec(selector.trim())?.[1])
    .flatMap((name) => (name ? [{ name, names: items(names) }] : [])),
);

describe("« Réduire les animations »", () => {
  it("trouve les classes dont l'animation est remplacée", () => {
    expect(replaced.map(({ name }) => name).sort()).toEqual(["animate-fade-up"]);
  });

  it("le mot du bas s'estompe sans monter ni descendre", () => {
    expect(reduced).toMatch(/\.toast \{\s*transition-property: opacity;/);
    expect(reduced).toMatch(/\.toast\[data-state="closed"\] \{\s*transform: none;/);
  });

  it.each(replaced)("$name garde autant d'animations, et ne sort que si elle sortait déjà", ({ name, names }) => {
    const before = animations(name);
    expect(names).toHaveLength(before.length);
    const leaves = before.some((item) => /\b[\w-]+-out\b/.test(item));
    expect(names.includes("fade-out")).toBe(leaves);
  });
});
