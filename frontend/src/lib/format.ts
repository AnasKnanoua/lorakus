/**
 * Dates, heures et durees ecrites en francais (pages Cours et Ma journee). « Aujourd'hui »
 * n'est jamais calcule ici : le jour, le nombre de jours restants et le fuseau viennent du
 * serveur (reglage du compte), pas de l'horloge de l'appareil.
 */

const DAY = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });
const DAY_WITH_YEAR = new Intl.DateTimeFormat("fr-FR", {
  weekday: "long",
  day: "numeric",
  month: "long",
  year: "numeric",
});

/** « vendredi 20 novembre » (avec l'annee si ce n'est pas celle en cours). `iso` : AAAA-MM-JJ. */
export function longDate(iso: string, now: Date = new Date()): string {
  const [year = 0, month = 1, day = 1] = iso.slice(0, 10).split("-").map(Number);
  // Date construite en heure locale : une date ISO lue en UTC reculerait d'un jour a l'ouest.
  const date = new Date(year, month - 1, day);
  return (year === now.getFullYear() ? DAY : DAY_WITH_YEAR).format(date);
}

/** « jeudi ». `iso` : AAAA-MM-JJ. */
export function weekday(iso: string): string {
  const [year = 0, month = 1, day = 1] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat("fr-FR", { weekday: "long" }).format(new Date(year, month - 1, day));
}

/** Le jour `days` jours après `iso` (AAAA-MM-JJ), sans fuseau. */
export function addDays(iso: string, days: number): string {
  return new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
}

/** Jours de `from` à `to` (AAAA-MM-JJ), sans fuseau. */
export function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000);
}

/**
 * Une date au bout d'une ligne : « hier », « vendredi » à moins d'une semaine, sinon « 25 nov. ».
 * `daysLeft` absent : le jour du serveur n'est pas connu, la date seule.
 */
export function shortDay(iso: string, daysLeft?: number): string {
  if (daysLeft !== undefined && Math.abs(daysLeft) <= 1) return relativeDay(daysLeft);
  if (daysLeft !== undefined && Math.abs(daysLeft) < 7) return weekday(iso);
  const [year = 0, month = 1, day = 1] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" }).format(new Date(year, month - 1, day));
}

/** « aujourd'hui », « demain », « dans 3 jours », « hier », « il y a 2 jours ». */
export function relativeDay(daysLeft: number): string {
  if (daysLeft === 0) return "aujourd'hui";
  if (daysLeft === 1) return "demain";
  if (daysLeft === -1) return "hier";
  return daysLeft > 1 ? `dans ${String(daysLeft)} jours` : `il y a ${String(-daysLeft)} jours`;
}

/** « 45 min », « 3 h », « 1 h 30 » (comme les cartes du chat). */
export function duration(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) return `${String(rest)} min`;
  return rest === 0 ? `${String(hours)} h` : `${String(hours)} h ${String(rest).padStart(2, "0")}`;
}

/** « 2 », « 0,5 » : virgule francaise. */
export function weight(value: number): string {
  return String(value).replace(".", ",");
}

/** Une semaine : la plus longue duree que le serveur accepte (MAX_ESTIMATE_MINUTES). */
const LONGEST = 7 * 24 * 60;

/**
 * Une duree saisie vers des minutes entieres : « 1,5 » et « 3 » (des heures), « 1h30 », « 1 h 30 »,
 * « 45 min ». Vide : null, pas de duree. Le reste : undefined, a refuser ; jamais null, qui
 * effacerait la duree sans le dire.
 */
export function hoursToMinutes(text: string): number | null | undefined {
  const typed = text.trim().toLowerCase();
  if (typed === "") return null;
  const parts =
    /^(?<hours>\d+(?:[.,]\d+)?)(?:\s*h)?$/.exec(typed) ??
    /^(?<hours>\d+)\s*h\s*(?<minutes>[0-5]?\d)(?:\s*min)?$/.exec(typed) ??
    /^(?<minutes>\d+)\s*min$/.exec(typed);
  if (!parts?.groups) return undefined;
  const { hours = "0", minutes = "0" } = parts.groups;
  const value = Number(hours.replace(",", ".")) * 60 + Number(minutes);
  return value > 0 && value <= LONGEST ? Math.max(1, Math.round(value)) : undefined;
}

/** Minutes vers la valeur du champ « heures » (« 1,5 »). */
export function minutesToHours(minutes: number | null): string {
  return minutes === null ? "" : weight(Math.round((minutes / 60) * 100) / 100);
}

/** « 09:00 » dans le fuseau donne (celui du compte), pas dans celui de l'appareil. */
export function clockTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone }).format(new Date(iso));
}

/** Jour local (AAAA-MM-JJ) d'un instant ISO, dans le fuseau donné, sinon celui de cet appareil. */
export function localDay(iso: string, timeZone?: string): string {
  const at = new Date(iso);
  if (timeZone !== undefined) return new Intl.DateTimeFormat("en-CA", { timeZone, dateStyle: "short" }).format(at);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${String(at.getFullYear())}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
}

/** « jusqu'à 14 h 30 », « jusqu'à demain, 9 h », sinon « jusqu'au 8 janv., 9 h » : comme le chat. */
export function untilTime(iso: string, timeZone?: string, now: Date = new Date()): string {
  const at = new Date(iso);
  const [hours = "0", minutes = "00"] = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone })
    .format(at)
    .split(":");
  const clock = `${String(Number(hours))} h${minutes === "00" ? "" : ` ${minutes}`}`;
  const days = daysBetween(localDay(now.toISOString(), timeZone), localDay(iso, timeZone));
  if (days <= 0) return `jusqu'à ${clock}`;
  if (days === 1) return `jusqu'à demain, ${clock}`;
  const day = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", timeZone }).format(at);
  return `jusqu'au ${day}, ${clock}`;
}

/** « à 17:30 », « demain à 07:00 », sinon « jeudi 26 novembre à 09:00 », dans le fuseau du
 * compte (celui de l'appareil s'il n'est pas encore connu). */
export function comingAt(iso: string, timeZone?: string, now: Date = new Date()): string {
  const at = new Date(iso);
  const day = (moment: Date) =>
    Date.parse(new Intl.DateTimeFormat("en-CA", { timeZone, dateStyle: "short" }).format(moment));
  const days = Math.round((day(at) - day(now)) / 86_400_000);
  const clock = `à ${new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone }).format(at)}`;
  if (days === 0) return clock;
  if (days === 1) return `demain ${clock}`;
  return `${new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long", timeZone }).format(at)} ${clock}`;
}
