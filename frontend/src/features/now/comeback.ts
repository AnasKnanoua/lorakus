import type { Comeback } from "@/api/notifications";
import { comingAt } from "@/lib/format";

/** Ce qui suit un « Plus tard », en une phrase : jamais une notification qui ne partira pas. */
export function comebackText({ returns_at, why, notify_at }: Comeback, timeZone?: string): string {
  if (returns_at === null) return "Ce rappel s'arrête avant : il ne reviendra pas.";
  const back = comingAt(returns_at, timeZone);
  if (notify_at === returns_at) return `Nouvelle notification ${back}${why === null ? "" : `, ${why}`}.`;
  if (notify_at === null) return `Ce rappel revient dans Ma journée ${back}, sans notification.`;
  return `Ce rappel revient dans Ma journée ${back}. Tes notifications du jour sont prises : la suivante arrivera ${comingAt(notify_at, timeZone)}.`;
}
