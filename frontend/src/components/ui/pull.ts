import { prefersReducedMotion } from "@/lib/motion";

/** Départ de la courbe `--ease-sheet` : y1 / x1. Sert à repartir à la vitesse du doigt. */
const CURVE_START = 0.72 / 0.32;
/** Vitesse d'un coup de doigt, en px par ms. */
const FLICK = 0.5;
const RETURN_MS = 220;
const SHORTEST_MS = 120;
const LONGEST_MS = 220;
/** La vitesse du lâcher se mesure sur les derniers instants, pas sur tout le geste. */
const RECENT_MS = 100;

/** Lâchée : la feuille part-elle ? Assez loin, OU assez vite ; jamais si le doigt remonte. */
export function leaves(offset: number, speed: number, height: number): boolean {
  if (speed < -0.1) return false;
  return speed > FLICK || offset > height * 0.4;
}

/** Durée de sortie, pour que la feuille quitte le doigt à la vitesse qu'il avait. */
export function leaveTime(offset: number, speed: number, height: number): number {
  const time = (CURVE_START * (height - offset)) / Math.max(speed, 0.01);
  return Math.round(Math.min(LONGEST_MS, Math.max(SHORTEST_MS, time)));
}

/** Un contenu déjà descendu garde son défilement : la feuille ne suit le doigt qu'en haut. */
function scrolled(target: EventTarget | null, sheet: HTMLElement): boolean {
  let element = target instanceof Element ? target : null;
  while (element) {
    if (element.scrollTop > 0) return true;
    if (element === sheet) return false;
    element = element.parentElement;
  }
  return false;
}

interface Drag {
  x: number;
  y: number;
  /** Où était la feuille quand le doigt s'est posé : elle peut être rattrapée en route. */
  base: number;
  offset: number;
  held: boolean;
  recent: { at: number; y: number }[];
}

/**
 * Tirer une feuille vers le bas pour la fermer, au doigt et sur téléphone seulement. Tant que le doigt
 * est posé, la feuille EST le doigt ; lâchée, elle part ou revient, et peut être reprise en route.
 * `touchmove` et non `pointermove` : lui seul peut choisir entre tirer et faire défiler.
 */
export function pullToClose(
  sheet: HTMLElement,
  scrim: () => HTMLElement | null,
  /** `held` : la feuille garde un texte ; elle revient à sa place, et `close` pose la question. */
  { held, close }: { held: () => boolean; close: () => void },
): () => void {
  let drag: Drag | null = null;
  let after: ReturnType<typeof setTimeout> | undefined;

  function place(offset: number, ms: number) {
    const veil = scrim();
    sheet.style.transition = ms > 0 ? `transform ${String(ms)}ms var(--ease-sheet)` : "none";
    sheet.style.transform = `translateY(${String(offset)}px)`;
    if (!veil) return;
    veil.style.transition = ms > 0 ? `opacity ${String(ms)}ms var(--ease-sheet)` : "none";
    veil.style.opacity = String(1 - Math.max(0, offset) / sheet.offsetHeight);
  }

  /** Seulement ce qui a été posé ici : Radix garde aussi des réglages dans `style`. */
  function clear() {
    for (const element of [sheet, scrim()]) {
      for (const name of ["transition", "transform", "opacity"]) element?.style.removeProperty(name);
    }
  }

  function start(event: TouchEvent) {
    const touch = event.touches[0];
    if (event.touches.length > 1 || !touch) return; // un second doigt ne change rien
    if (window.matchMedia("(width >= 40rem)").matches || sheet.dataset["state"] === "closed") return;
    clearTimeout(after);
    const base = new DOMMatrix(getComputedStyle(sheet).transform).m42;
    const held = base > 1;
    drag = { x: touch.clientX, y: touch.clientY, base, offset: base, held, recent: [] };
    if (held) place(base, 0);
  }

  function move(event: TouchEvent) {
    const touch = event.touches[0];
    if (!drag || !touch) return;
    if (!drag.held) {
      const down = touch.clientY - drag.y;
      const across = Math.abs(touch.clientX - drag.x);
      if (down <= across || !event.cancelable || scrolled(event.target, sheet)) {
        drag = null; // c'est un défilement, ou un geste de côté
        return;
      }
      drag.held = true;
      drag.y = touch.clientY; // le seuil du navigateur ne doit pas faire sauter la feuille
    }
    event.preventDefault();
    const offset = drag.base + touch.clientY - drag.y;
    // Au-dessus de sa place, elle résiste au lieu de s'arrêter net.
    drag.offset = offset < 0 ? -2 * Math.sqrt(-offset) : offset;
    drag.recent = [...drag.recent.filter((p) => event.timeStamp - p.at < RECENT_MS), { at: event.timeStamp, y: offset }];
    place(drag.offset, 0);
  }

  function end(event: TouchEvent) {
    const now = drag;
    drag = null;
    if (!now?.held) return;
    const first = now.recent[0];
    const last = now.recent.at(-1);
    // Un doigt arrêté avant de se lever n'a plus de vitesse.
    const time = first ? event.timeStamp - first.at : 0;
    const speed = first && last && time > 0 && event.timeStamp - last.at < RECENT_MS ? (last.y - first.y) / time : 0;
    const height = sheet.offsetHeight;
    const asked = event.type === "touchend" && leaves(now.offset, speed, height);
    const leaving = asked && !held();
    if (asked && !leaving) close();
    if (prefersReducedMotion()) {
      // Sans trajet : elle s'efface là où elle est (styles.css), ou reprend sa place.
      const { transform } = sheet.style;
      clear();
      if (leaving) {
        sheet.style.transform = transform;
        close();
      }
      return;
    }
    const ms = leaving ? leaveTime(now.offset, speed, height) : RETURN_MS;
    place(leaving ? height : 0, ms);
    after = setTimeout(() => {
      if (!leaving) {
        clear();
        return;
      }
      // Déjà sortie de l'écran : rien à rejouer, Radix peut la retirer tout de suite.
      for (const element of [sheet, scrim()]) element?.style.setProperty("animation", "none");
      close();
    }, ms);
  }

  sheet.addEventListener("touchstart", start, { passive: true });
  sheet.addEventListener("touchmove", move, { passive: false });
  sheet.addEventListener("touchend", end);
  sheet.addEventListener("touchcancel", end);
  return () => {
    clearTimeout(after);
    sheet.removeEventListener("touchstart", start);
    sheet.removeEventListener("touchmove", move);
    sheet.removeEventListener("touchend", end);
    sheet.removeEventListener("touchcancel", end);
  };
}
