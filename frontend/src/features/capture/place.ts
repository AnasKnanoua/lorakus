import { useSyncExternalStore } from "react";

/** Où est le bouton : son côté, et sa hauteur entre le bas (0) et le haut (1) de la page. */
export interface Place {
  left: boolean;
  up: number;
}

const KEY = "lorakus.capture.place";
const DEFAULT: Place = { left: false, up: 0 };

const listeners = new Set<() => void>();
/** Sans stockage (navigation privée), la place vaut jusqu'à la fermeture. */
let memory: string | null = null;
let last: { raw: string | null; place: Place } = { raw: null, place: DEFAULT };

function read(): string | null {
  try {
    return window.localStorage.getItem(KEY);
  } catch {
    return memory;
  }
}

/** Une proportion, pas des pixels : la place reste dans la page quand l'écran change de taille. */
function parse(raw: string | null): Place {
  try {
    const { left, up } = JSON.parse(raw ?? "") as Partial<Place>;
    if (typeof left !== "boolean" || typeof up !== "number" || !Number.isFinite(up)) return DEFAULT;
    return { left, up: Math.min(1, Math.max(0, up)) };
  } catch {
    return DEFAULT;
  }
}

function current(): Place {
  const raw = read();
  if (raw !== last.raw) last = { raw, place: parse(raw) };
  return last.place;
}

export function savePlace(place: Place): void {
  memory = JSON.stringify(place);
  try {
    window.localStorage.setItem(KEY, memory);
  } catch {
    // Gardée en mémoire seulement.
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function usePlace(): Place {
  return useSyncExternalStore(subscribe, current);
}
