import type { LucideIcon } from "lucide-react";
import {
  Brain,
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
  to: "/today" | "/maintenant" | "/" | "/discussions";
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
  { label: "Discuter", to: "/discussions", icon: MessageCircle, pages: ["/discussions"] },
];

const ONE_PROJECT = "/projets/";

/** L'endroit où l'on est, page d'un projet comprise. */
export function isAt(place: Place, path: string): boolean {
  return place.pages.includes(path.startsWith(ONE_PROJECT) ? "/projets" : path);
}

/** Dans une conversation, la barre s'efface : la place est au champ, le retour est en haut. */
export function inConversation(path: string): boolean {
  return path === "/nouvelle" || path.startsWith("/c/");
}

export interface Parent {
  label: string;
  to: "/" | "/reglages" | "/discussions" | "/projets";
}

const THINGS: Parent = { label: "Mes choses", to: "/" };
const SETTINGS: Parent = { label: "Réglages", to: "/reglages" };
const PARENTS: Readonly<Record<string, Parent>> = {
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
};

/** La page au-dessus de celle-ci : toujours la meme, d'ou qu'on vienne. Absente pour les quatre endroits. */
export function parentOf(path: string): Parent | undefined {
  if (inConversation(path)) return { label: "Discuter", to: "/discussions" };
  if (path.startsWith(ONE_PROJECT)) return { label: "Projets", to: "/projets" };
  return PARENTS[path];
}

function depth(path: string): number {
  const parent = parentOf(path);
  return parent ? 1 + depth(parent.to) : 0;
}

/**
 * Le mouvement d'une page a l'autre (styles.css, « Pages »). Entrer et revenir : le meme trajet, en sens
 * inverse. Rien entre deux endroits de la barre du bas, changes des dizaines de fois par jour.
 */
export function moveBetween(from: string, to: string): "enter" | "back" | "compose" | null {
  if (from === "/nouvelle" && inConversation(to)) return "compose"; // le champ glisse a sa place
  const step = depth(to) - depth(from);
  return step === 0 ? null : step > 0 ? "enter" : "back";
}

/** Barre laterale de l'ordinateur, a plat ; Discuter n'y est pas : les conversations sont juste dessous. */
export interface NavItem {
  id: string;
  label: string;
  to: "/today" | "/maintenant" | "/" | "/memoire" | "/academic" | "/projets" | "/calendriers";
  icon: LucideIcon;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { id: "today", label: "Ma journée", to: "/today", icon: Sun },
  { id: "now", label: "Quoi faire", to: "/maintenant", icon: CirclePlay },
  { id: "things", label: "Mes choses", to: "/", icon: LayoutGrid },
  { id: "memory", label: "Mémoire", to: "/memoire", icon: Brain },
  { id: "academic", label: "Cours", to: "/academic", icon: GraduationCap },
  { id: "projects", label: "Projets", to: "/projets", icon: FolderKanban },
  { id: "calendars", label: "Calendriers", to: "/calendriers", icon: CalendarSync },
];
