import type { Comeback } from "@/api/notifications";
import { comingAt } from "@/lib/format";

/** Ce qui suit un « Plus tard », en trois morceaux qui se lisent à la suite : quoi, quand (affiché
 * en grand), pourquoi. Jamais une notification qui ne partira pas. */
export function comebackParts(
  { returns_at, why, notify_at }: Comeback,
  timeZone?: string,
): { what: string; when?: string; reason?: string | undefined } {
  if (returns_at === null) return { what: "Ce rappel ne reviendra pas : il s'arrête avant." };
  const when = comingAt(returns_at, timeZone);
  if (notify_at === returns_at) {
    return { what: "Nouvelle notification", when, reason: why === null ? undefined : `${upperFirst(why)}.` };
  }
  return {
    what: "De retour dans Ma journée",
    when,
    reason:
      notify_at === null
        ? "Sans notification."
        : `Tes notifications du jour sont prises : la suivante arrivera ${comingAt(notify_at, timeZone)}.`,
  };
}

function upperFirst(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
