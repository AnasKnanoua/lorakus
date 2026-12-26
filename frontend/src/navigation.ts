import type { LucideIcon } from "lucide-react";
import {
  CalendarSync,
  CirclePlay,
  FolderKanban,
  GraduationCap,
  LayoutGrid,
  MessageCircle,
  Sun,
} from "lucide-react";

/**
 * Destinations de l'application, declarees ici et nulle part ailleurs (docs/frontend.md,
 * « Navigation ») : la barre a quatre mots du telephone, la barre laterale de l'ordinateur, et
 * la page ou mene le retour.
 */

/** Une entree de la barre du bas. `pages` : les adresses qui se trouvent « dans » cet endroit. */
export interface Place {
  label: string;
  to: "/today" | "/maintenant" | "/" | "/nouvelle";
  icon: LucideIcon;
  pages: readonly string[];
}

export const PLACES: readonly Place[] = [
  { label: "Ma journée", to: "/today", icon: Sun, pages: ["/today"] },
  { label: "Quoi faire", to: "/maintenant", icon: CirclePlay, pages: ["/maintenant"] },
  {
    label: "Mes choses",
    to: "/",
    icon: LayoutGrid,
    pages: [
      "/",
      "/rappels",
      "/resume",
      "/academic",
      "/projets",
      "/idees",
      "/revisions",
      "/calendriers",
      "/reglages",
      "/memoire",
      "/notifications",
      "/donnees",
    ],
  },
  // Droit sur le champ : c'est ce qui sert le plus. Les conversations d'avant sont a un appui de la.
  { label: "Discuter", to: "/nouvelle", icon: MessageCircle, pages: ["/nouvelle", "/discussions"] },
];

const ONE_PROJECT = "/projets/";

/** L'endroit où l'on est, page d'un projet comprise. */
export function isAt(place: Place, path: string): boolean {
  return place.pages.includes(path.startsWith(ONE_PROJECT) ? "/projets" : path);
}

/** Dans une conversation, la barre s'efface : la place est au champ, le retour est en haut. */
export function inConversation(path: string): boolean {
  return path.startsWith("/c/");
}

/** Là où l'on écrit déjà : « Noter » n'y est pas. */
export function isWriting(path: string): boolean {
  return path === "/nouvelle" || inConversation(path);
}

export interface Parent {
  label: string;
  to: "/" | "/reglages" | "/nouvelle" | "/discussions" | "/projets";
}

const THINGS: Parent = { label: "Mes choses", to: "/" };
const SETTINGS: Parent = { label: "Réglages", to: "/reglages" };
const PARENTS: Readonly<Record<string, Parent>> = {
  "/rappels": THINGS,
  "/resume": THINGS,
  "/academic": THINGS,
  "/projets": THINGS,
  "/idees": THINGS,
  "/revisions": THINGS,
  "/calendriers": THINGS,
  "/reglages": THINGS,
  "/memoire": SETTINGS,
  "/notifications": SETTINGS,
  "/donnees": SETTINGS,
  "/discussions": { label: "Discuter", to: "/nouvelle" },
};

/** La page au-dessus de celle-ci : toujours la meme, d'ou qu'on vienne. Absente pour les quatre endroits. */
export function parentOf(path: string): Parent | undefined {
  if (inConversation(path)) return { label: "Conversations", to: "/discussions" };
  if (path.startsWith(ONE_PROJECT)) return { label: "Projets", to: "/projets" };
  return PARENTS[path];
}

/** Les pages au-dessus de celle-ci, de la plus proche a la plus haute. */
function above(path: string): string[] {
  const parent = parentOf(path);
  return parent ? [parent.to, ...above(parent.to)] : [];
}

/** La ligne de la barre laterale a allumer : la page elle-meme, sinon celle au-dessus qui y figure. */
export function sidebarPlace(path: string): string | undefined {
  const rows: string[] = [...NAV_ITEMS.map((item) => item.to), "/reglages"];
  return [path, ...above(path)].find((page) => rows.includes(page));
}

export type Move = "enter" | "back" | "compose";

/**
 * Le mouvement d'une page a l'autre (styles.css, « Pages »). Entrer dans une page et en revenir : le meme
 * trajet, en sens inverse. Rien pour la barre du bas, touchee des dizaines de fois par jour.
 * `undo` : le retour du navigateur ou du telephone, qui defait le mouvement de l'aller.
 */
export function moveBetween(from: string, to: string, undo = false): Move | null {
  if (undo) {
    const there = moveBetween(to, from);
    return there === "enter" ? "back" : there === "back" ? "enter" : null;
  }
  if (from === "/nouvelle" && inConversation(to)) return "compose"; // le champ glisse a sa place
  if (above(from).includes(to)) return "back";
  return above(to).length > above(from).length ? "enter" : null;
}

/** Barre laterale de l'ordinateur, a plat ; Discuter n'y est pas : les conversations sont juste dessous. */
export interface NavItem {
  id: string;
  label: string;
  to: "/today" | "/maintenant" | "/" | "/academic" | "/projets" | "/calendriers";
  icon: LucideIcon;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { id: "today", label: "Ma journée", to: "/today", icon: Sun },
  { id: "now", label: "Quoi faire", to: "/maintenant", icon: CirclePlay },
  { id: "things", label: "Mes choses", to: "/", icon: LayoutGrid },
  { id: "academic", label: "Cours", to: "/academic", icon: GraduationCap },
  { id: "projects", label: "Projets", to: "/projets", icon: FolderKanban },
  { id: "calendars", label: "Calendriers", to: "/calendriers", icon: CalendarSync },
];
