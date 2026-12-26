/** Les couleurs qui distinguent un cours ou un projet des autres ; son nom est toujours écrit à côté. */
const HUES = ["accent", "course", "project", "revision", "alert"] as const;
export type Hue = (typeof HUES)[number];

/**
 * Une couleur par identifiant, toutes différentes jusqu'à cinq. Chacun part de la sienne et prend la
 * suivante si elle est prise : en ajouter un change rarement celles des autres.
 */
export function hues(ids: string[]): Map<string, Hue> {
  const given = new Map<string, Hue>();
  const free = new Set<Hue>();
  for (const id of [...ids].sort()) {
    if (free.size === 0) HUES.forEach((hue) => free.add(hue));
    const start = Array.from(id).reduce((sum, char) => (sum * 31 + char.charCodeAt(0)) >>> 0, 0);
    const hue = HUES.map((_, i) => HUES[(start + i) % HUES.length]).find((h) => h !== undefined && free.has(h));
    if (hue === undefined) continue;
    free.delete(hue);
    given.set(id, hue);
  }
  return given;
}
