/**
 * « TP de réseaux pour vendredi » : le jour et le cours, lus par des règles, sans modèle de langage
 * (D-AC). Les règles de dates sont celles du serveur (`core/reminders/when.py`). Un doute, deux jours
 * possibles ou rien du tout donnent `null` : la feuille le montre vide, elle ne devine jamais.
 */

import { addDays } from "@/lib/format";

export interface Read {
  /** AAAA-MM-JJ. */
  due: string | null;
  course: string | null;
  /** Le texte sans les mots du jour. */
  title: string;
}

const DAYS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"];
const MONTHS = ["jan", "fev", "mar", "avr", "mai", "juin", "juil", "aou", "sep", "oct", "nov", "dec"];
const NUMBERS = ["zero", "un", "deux", "trois", "quatre", "cinq", "six"];
/** Au-delà, le jour vient de passer : « 3 novembre » écrit le 18 ne veut pas dire l'an prochain. */
const FAR = 300;

const WEEKDAY = `(?<weekday>${DAYS.slice(1).join("|")}|dimanche)`;
const MONTH =
  "(?<month>janv(?:ier)?|fev(?:r(?:ier)?)?|mars|avr(?:il)?|mai|juin|juil(?:let)?|aout|sept(?:embre)?|oct(?:obre)?|nov(?:embre)?|dec(?:embre)?)";
const NUMBER = "(?<number>1er|premier|0?[1-9]|[12]\\d|3[01])";

const WORDS = new RegExp(
  "(?<![a-z0-9])(?:" +
    [
      "(?<today>aujourd'hui|ce soir)",
      "(?<after>apres[- ]demain)",
      "(?<tomorrow>demain)",
      `dans (?<count>\\d{1,3}|une?|${NUMBERS.slice(2).join("|")}) (?<unit>jours?|semaines?)`,
      // « vendredi », « vendredi 20 », « vendredi 20 novembre 2026 », « 20/11 ».
      `(?:${WEEKDAY}(?: (?:le )?(?=\\d|premier)|(?![a-z0-9])))?(?:${NUMBER}(?:(?: ${MONTH}\\.?|/(?<slash>0?[1-9]|1[0-2]))(?:[ /](?<year>20\\d\\d))?)?)?`,
    ].join("|") +
    // Ni « 9 h » ni « 3/4 » : ce ne sont pas des jours.
    ")(?![a-z0-9/]| h(?![a-z]))(?<tail> (?:prochain|dernier|passe|en huit|en quinze|de la semaine (?:prochaine|suivante))(?![a-z0-9]))?",
  "g",
);
/** Ce qui annonce une échéance, juste avant le jour. */
const FOR = /(?:^|(?<=[^a-z0-9]))(?:(?:a (?:rendre|faire|finir)|pour|avant|d'ici|jusqu'a|jusqu'au)[ ,]+)+(?:(?:le|ce|au) )?$/;
const ON = /(?:^|(?<=[^a-z0-9]))(?:le|ce) $/;
/** « le cours de mardi » : un jour, pas une échéance. Un examen, lui, est bien « du 3 décembre ». */
const OF = /(?:^|[^a-z0-9])(?:du|de|d'|sur|depuis)(?: ?(?:le|la) )? ?$/;
const HOUR_NEXT = /^ (?:matin|midi|apres-midi|soir|(?:(?:a|vers|avant) )?\d)/;

const END = /^[\s.!]*$/;

const weekdayOf = (iso: string) => new Date(`${iso}T00:00:00Z`).getUTCDay();

/** Minuscules, sans accents, même longueur que `text` : les places restent les mêmes. */
function plain(text: string): string {
  return text.replace(/[^ -@[-~]/g, (c) => (c === "’" ? "'" : /\s/.test(c) ? " " : (c.normalize("NFD").toLowerCase()[0] ?? c)));
}

/** Le jour du mois : aujourd'hui, ou la prochaine fois qu'il arrive. */
function dated(number: number, month: number | undefined, year: number | undefined, today: string): string | null {
  const fits = (iso: string) => Number(iso.slice(8)) === number && (month === undefined || Number(iso.slice(5, 7)) === month);
  if (year !== undefined && month !== undefined) {
    const from = `${String(year)}-${String(month).padStart(2, "0")}-01`;
    const iso = addDays(from, number - 1);
    return fits(iso) ? iso : null; // « 31 février » déborde sur mars
  }
  for (let ahead = 0; ahead <= FAR; ahead += 1) {
    const iso = addDays(today, ahead);
    if (fits(iso)) return iso;
  }
  return null;
}

function dayOf(said: Record<string, string | undefined>, tail: string, nextWeek: boolean, today: string): string | null {
  if (said.today) return today;
  if (said.tomorrow) return addDays(today, 1);
  if (said.after) return addDays(today, 2);
  if (said.count && said.unit) {
    const count = /\d/.test(said.count) ? Number(said.count) : Math.max(1, NUMBERS.indexOf(said.count));
    const days = said.unit.startsWith("s") ? count * 7 : count;
    return days <= FAR ? addDays(today, days) : null;
  }
  const weekday = said.weekday ? DAYS.indexOf(said.weekday) : null;
  if (said.number) {
    const number = /^(?:1er|premier)$/.test(said.number) ? 1 : Number(said.number);
    const named = said.month ? MONTHS.findIndex((m) => said.month?.startsWith(m)) + 1 : undefined;
    const month = said.slash ? Number(said.slash) : named;
    const iso = dated(number, month, said.year ? Number(said.year) : undefined, today);
    // « vendredi 21 » alors que le 21 est un samedi : l'un des deux est faux.
    return iso !== null && weekday !== null && weekdayOf(iso) !== weekday ? null : iso;
  }
  if (weekday === null) return null;
  const now = weekdayOf(today);
  const coming = (weekday - now + 7) % 7 || 7;
  const untilSunday = (7 - now) % 7;
  if (nextWeek) return addDays(today, untilSunday + (weekday || 7));
  if (tail === "en huit") return addDays(today, coming + 7);
  if (tail === "en quinze") return addDays(today, coming + 14);
  // « vendredi prochain », dit un mercredi : dans deux jours ou dans neuf ? On ne sait pas.
  if (tail === "prochain" && coming <= untilSunday) return null;
  return addDays(today, coming);
}

interface Hit {
  iso: string | null;
  start: number;
  end: number;
  /** Ces mots peuvent quitter le titre sans y laisser un morceau de phrase. */
  loose: boolean;
  strength: "for" | "plain" | "of";
}

function days(text: string, today: string): Hit[] {
  const nextWeek = /semaine (?:prochaine|suivante)/.test(text);
  const hits: Hit[] = [];
  for (const match of text.matchAll(WORDS)) {
    const said = match.groups ?? {};
    const tail = (said.tail ?? "").trim();
    if (match[0].trim() === "" || tail === "dernier" || tail === "passe") continue;
    const before = text.slice(0, match.index);
    const lead = FOR.exec(before) ?? ON.exec(before);
    const strength = FOR.test(before) ? "for" : OF.test(before) ? "of" : "plain";
    const end = match.index + match[0].length;
    // « 4 », « 3/4 » : un numéro d'exercice, sauf si la phrase dit que c'est un jour.
    if (said.number && !said.month && !said.weekday) {
      const closing = strength === "for" || END.test(text.slice(end));
      if (!(said.slash ? lead : lead?.[0].endsWith("le ") && closing)) continue;
    }
    const loose = strength !== "of" && !HOUR_NEXT.test(text.slice(end)) && (!nextWeek || tail.startsWith("de la"));
    hits.push({ iso: dayOf(said, tail, nextWeek, today), start: match.index - (lead?.[0].length ?? 0), end, loose, strength });
  }
  return hits;
}

/** Le jour de l'échéance, s'il n'y en a qu'un possible. */
function deadline(text: string, today: string, exam: boolean): Hit | null {
  const hits = days(text, today);
  const strong = hits.filter((h) => h.strength === "for");
  const kept = strong.length > 0 ? strong : hits.filter((h) => exam || h.strength !== "of");
  const [first] = kept;
  return first && first.iso !== null && kept.every((h) => h.iso === first.iso) ? first : null;
}

/** Un numéro se lit à part : « csec504 », « CSEC 504 » et « CSEC-504 » donnent les mêmes mots, comme sur le serveur. */
const tokens = (text: string) => text.replace(/([a-z])(?=\d)/g, "$1 ").split(/[^a-z0-9]+/).filter(Boolean);
const stem = (word: string) => word.replace(/[sx]$/, "");
/** Des mots qui ne disent pas de quel cours il s'agit. */
const COMMON = new Set(
  tokens("cours projet devoir exercice examen partiel controle expose rapport travaux pratique dans avec pour").map(stem),
);

const numberAt = (words: string[], i: number) => (/^\d+$/.test(words[i] ?? "") ? (words[i] ?? null) : null);

/** Le cours nommé dans la phrase, en entier (« réseaux ») ou par son début (« stats », « maths »). */
function courseIn(written: string, courses: readonly { id: string; name: string }[]): string | null {
  const text = plain(written);
  const words = tokens(text);
  const whole = courses.filter(({ name }) => {
    const said = tokens(plain(name)).join(" ");
    // « SI » n'est pas « si » : un nom de deux lettres doit être écrit pareil.
    if (said.replace(" ", "").length <= 2) return said !== "" && written.split(/[^\p{L}\p{N}]+/u).includes(name.trim());
    return ` ${words.map(stem).join(" ")} `.includes(` ${said.split(" ").map(stem).join(" ")} `);
  });
  if (whole.length > 0) {
    // « Réseaux » et « Réseaux avancés » : le plus long des deux est celui qui est écrit.
    const longest = Math.max(...whole.map((c) => c.name.length));
    const best = whole.filter((c) => c.name.length === longest);
    return best.length === 1 && best[0] ? best[0].id : null;
  }
  const clues = words
    .map((word, i) => ({ clue: stem(word), number: numberAt(words, i + 1) }))
    .filter(({ clue }) => clue.length >= 4 && !COMMON.has(clue));
  const partly = courses.filter(({ name }) =>
    tokens(plain(name)).some((part, i, parts) => {
      const own = numberAt(parts, i + 1);
      // « maths 11 » n'est pas « Maths 1 » : deux numéros différents, deux cours.
      const same = (number: string | null) => number === null || own === null || number === own;
      return !COMMON.has(stem(part)) && clues.some(({ clue, number }) => part.startsWith(clue) && same(number));
    }),
  );
  return partly.length === 1 && partly[0] ? partly[0].id : null;
}

/**
 * `today` : le jour du serveur, absent tant qu'il n'est pas connu (aucun jour n'est alors lu).
 * `corrected` : le jour a été choisi au calendrier.
 */
export function readPhrase(
  written: string,
  { today, courses, exam = false, corrected = false }: {
    today: string | undefined;
    courses: readonly { id: string; name: string }[];
    exam?: boolean;
    corrected?: boolean;
  },
): Read {
  const text = written.normalize("NFC").replace(/\s+/g, " ").trim();
  const flat = plain(text);
  const day = today === undefined ? null : deadline(flat, today, exam);
  const read = { due: day?.iso ?? null, course: courseIn(text, courses) };
  if (!day) return { ...read, title: text };
  // « Lire Vendredi » : sans « pour », et la date corrigée, ce mot-là faisait partie du titre.
  const cut = day.loose && (day.strength === "for" || (END.test(flat.slice(day.end)) && !corrected));
  const kept = `${text.slice(0, day.start).trimEnd()} ${text.slice(day.end).trimStart()}`;
  const title = kept.replace(/^[\s,;:.]+|[\s,;:.]+$/g, "").replace(/ (?=[,.])/g, "");
  return { ...read, title: cut && title !== "" ? title : text };
}
