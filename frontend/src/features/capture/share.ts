/**
 * « Partager → Lorakus » (D-AL). Le service worker (public/sw.js) garde ce qu'Android lui envoie
 * dans un cache de ce téléphone, sous ce même nom ; la page le lit ici, et l'efface une fois la
 * réponse donnée. C'est du contenu externe : un texte à montrer, jamais plus.
 */
const SHARES = "lorakus-shares";
const MAX_CHARS = 4096; // la limite de POST /api/v1/capture

export interface Fields {
  title: string;
  text: string;
  url: string;
}

/** Une ligne lisible, comme le serveur l'écrira (`clean_line`) : ce qu'on voit est ce qui sera noté. */
function line(text: string): string {
  return text
    .normalize("NFC")
    .replace(/[\p{Cf}\p{Cs}]/gu, "") // invisibles, et moitiés de caractère laissées par une coupe
    .replace(/[\s\p{Cc}]+/gu, " ")
    .trim();
}

/** L'adresse que dit ce mot, sans la ponctuation autour ; nulle si ce n'est pas un lien. */
function link(word: string): string | null {
  const bare = word.replace(/^[(<«"'“]+|[)>»"'”.,;:!?…]+$/g, "");
  if (!/^https?:\/\//i.test(bare)) return null;
  try {
    return new URL(bare).href;
  } catch {
    return null;
  }
}

const says = (text: string, part: string) => ` ${text.toLowerCase()} `.includes(` ${part.toLowerCase()} `);

/**
 * Titre, texte et lien en une phrase, chaque chose une fois : Android met souvent le lien dans le
 * texte, et beaucoup d'applications répètent le titre dans le texte.
 */
export function sharedText(fields: Fields): string {
  const title = line(fields.title);
  const words = line(fields.text).split(" ");
  const plain = words.filter((word) => link(word) === null).join(" ");
  const parts =
    plain !== "" && says(title, plain)
      ? [title, ...words.filter((word) => link(word) !== null)]
      : [says(plain, title) ? "" : title, ...words];
  const seen = new Set<string>();
  const once = [...parts, line(fields.url)]
    .join(" ")
    .split(" ")
    .filter((word) => {
      const address = link(word);
      if (address === null) return true;
      if (seen.has(address)) return false;
      seen.add(address);
      return true;
    })
    .join(" ");
  return line(once.slice(0, MAX_CHARS));
}

/** Vide s'il n'y a rien à lire dedans. Une panne du stockage remonte : elle ne doit rien effacer. */
async function read(cache: Cache, key: Request): Promise<string> {
  const raw = (await (await cache.match(key))?.text()) ?? "";
  try {
    return sharedText(JSON.parse(raw) as Fields);
  } catch {
    return "";
  }
}

/** Le partage le plus récent resté sans réponse. */
export async function lastShare(): Promise<string | null> {
  try {
    const cache = await caches.open(SHARES);
    for (const key of (await cache.keys()).toReversed()) {
      const text = await read(cache, key);
      if (text !== "") return text;
      await cache.delete(key); // rien de lisible : rien à demander
    }
  } catch {
    // Stockage absent, ou en panne : le partage attend la prochaine ouverture.
  }
  return null;
}

/** La réponse est donnée : ce partage quitte le téléphone, autant de fois qu'il a été envoyé. */
export async function forgetShare(answered: string): Promise<void> {
  try {
    const cache = await caches.open(SHARES);
    for (const key of await cache.keys()) {
      if ((await read(cache, key)) === answered) await cache.delete(key);
    }
  } catch {
    // Il sera montré de nouveau ; le serveur refuse déjà une idée en double.
  }
}

/** À la déconnexion : plus rien de personnel sur ce téléphone. */
export async function forgetShares(): Promise<void> {
  try {
    await caches.delete(SHARES);
  } catch {
    // Pas de stockage : rien à effacer.
  }
}
