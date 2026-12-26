const FRIDAY = 5;
const MONDAY = 1;

/** Le jour `days` jours après `iso` (AAAA-MM-JJ), sans fuseau : tout est compté en UTC. */
function plus(iso: string, days: number): Date {
  return new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86_400_000);
}

/** « Demain », le prochain vendredi, le prochain lundi, « Dans 7 jours » : chaque date une seule fois. */
export function dueChoices(today: string): { iso: string; label: string }[] {
  const weekday = plus(today, 0).getUTCDay();
  const until = (day: number) => (day - weekday + 7) % 7 || 7;
  const choices: [number, string][] = [
    [1, "Demain"],
    [until(FRIDAY), "Vendredi"],
    [until(MONDAY), "Lundi"],
    [7, "Dans 7 jours"],
  ];
  const seen = new Set([1, 7]);
  return choices
    .filter(([days, label]) => label === "Demain" || label === "Dans 7 jours" || !seen.has(days))
    .sort(([a], [b]) => a - b)
    .map(([days, label]) => ({ iso: plus(today, days).toISOString().slice(0, 10), label }));
}
