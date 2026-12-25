import { useEffect, useRef, type MouseEvent, type PointerEvent } from "react";

import { savePlace } from "./place";

const HOLD_MS = 420;
/** Le doigt tremble : en dessous, c'est encore un appui. */
const SLACK_PX = 12;
/** Écart gardé avec les bords de la page. */
export const MARGIN_PX = 16;

interface Press {
  x: number;
  y: number;
  timer: ReturnType<typeof setTimeout>;
  /** Mesurés quand le bouton se soulève. */
  box?: DOMRect;
  area?: DOMRect;
}

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), Math.max(low, high));

/**
 * Appui bref : `onTap`. Appui long : le bouton se soulève et suit le doigt sans sortir de la page
 * (son parent positionné), puis se range du côté le plus proche. Au doigt, tout est géré ici :
 * l'appui long du navigateur ouvrait un menu et avalait le toucher suivant.
 */
export function useLongPressMove(onTap: () => void) {
  const button = useRef<HTMLButtonElement>(null);
  const press = useRef<Press | null>(null);
  const moved = useRef(false);

  useEffect(() => {
    const element = button.current;
    if (!element) return undefined;
    // React pose ses écouteurs de toucher en « passif » : preventDefault n'y ferait rien.
    const own = (event: Event) => {
      event.preventDefault();
    };
    element.addEventListener("touchstart", own, { passive: false });
    element.addEventListener("contextmenu", own);
    return () => {
      clearTimeout(press.current?.timer);
      element.removeEventListener("touchstart", own);
      element.removeEventListener("contextmenu", own);
    };
  }, []);

  /** Le « click » de la souris suit aussitôt ; après, un lecteur d'écran doit pouvoir appuyer. */
  function ignoreClick() {
    moved.current = true;
  }

  function lift() {
    const element = button.current;
    const area = element?.offsetParent?.getBoundingClientRect();
    if (!element || !area || !press.current) return;
    press.current.box = element.getBoundingClientRect();
    press.current.area = area;
    element.dataset["lifted"] = "true";
    // Absent de Safari, malgré le type.
    (navigator as Partial<Navigator>).vibrate?.(12);
  }

  /** Coin du bouton sous le doigt, gardé dans la page. */
  function corner(event: PointerEvent, { x, y }: Press, box: DOMRect, area: DOMRect) {
    return {
      x: clamp(box.left + event.clientX - x, area.left + MARGIN_PX, area.right - MARGIN_PX - box.width),
      y: clamp(box.top + event.clientY - y, area.top + MARGIN_PX, area.bottom - MARGIN_PX - box.height),
    };
  }

  function end() {
    clearTimeout(press.current?.timer);
    press.current = null;
    if (button.current) {
      delete button.current.dataset["lifted"];
      button.current.style.translate = "";
    }
  }

  const handlers = {
    onPointerDown(event: PointerEvent<HTMLButtonElement>) {
      if (event.button !== 0) return;
      moved.current = false;
      // Absent de jsdom, malgré le type.
      (event.currentTarget as Partial<HTMLButtonElement>).setPointerCapture?.(event.pointerId);
      press.current = { x: event.clientX, y: event.clientY, timer: setTimeout(lift, HOLD_MS) };
    },
    onPointerMove(event: PointerEvent<HTMLButtonElement>) {
      const now = press.current;
      if (!now) return;
      if (now.box && now.area) {
        const to = corner(event, now, now.box, now.area);
        event.currentTarget.style.translate = `${String(to.x - now.box.left)}px ${String(to.y - now.box.top)}px`;
      } else if (Math.hypot(event.clientX - now.x, event.clientY - now.y) > SLACK_PX) {
        ignoreClick(); // un glissement n'est pas un appui
        end();
      }
    },
    onPointerUp(event: PointerEvent<HTMLButtonElement>) {
      const now = press.current;
      setTimeout(() => {
        moved.current = false;
      }, 60);
      if (!now) return;
      if (now.box && now.area) {
        const { box, area } = now;
        const to = corner(event, now, box, area);
        const travel = area.height - 2 * MARGIN_PX - box.height;
        ignoreClick();
        savePlace({
          left: to.x + box.width / 2 < area.left + area.width / 2,
          up: travel > 0 ? (area.bottom - MARGIN_PX - box.height - to.y) / travel : 0,
        });
      } else if (event.pointerType !== "mouse") {
        onTap();
      }
      end();
    },
    onPointerCancel: end,
    /** Souris, clavier et lecteur d'écran. `preventDefault` : Radix n'ouvre pas une seconde fois. */
    onClick(event: MouseEvent) {
      event.preventDefault();
      if (!moved.current) onTap();
    },
  };
  return { button, handlers };
}
