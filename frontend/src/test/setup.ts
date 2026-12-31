import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
});

// L'horloge des tests part du jour du faux serveur (fakeApi.ts) et avance normalement. A l'heure
// reelle, « 15 novembre » devenait « 15 novembre 2026 » le 1er janvier, et des tests echouaient.
const RealDate = Date;
const behind = RealDate.now() - RealDate.parse("2026-11-18T10:00:00Z");
globalThis.Date = new Proxy(RealDate, {
  construct: (target, args: unknown[], self) => Reflect.construct(target, args.length === 0 ? [target.now() - behind] : args, self) as Date,
  apply: (target) => new target(target.now() - behind).toString(),
  get: (target, key) => (key === "now" ? () => target.now() - behind : (Reflect.get(target, key) as unknown)),
});

// Les tests cherchent les textes comme on les tape, avec des espaces ordinaires (« Terminer « X » ? »).
// Les espaces insecables ont leur propre test, sur la vraie fonction : src/typo/spaces.test.tsx.
vi.mock("@/typo/spaces", async (original) => ({
  ...(await original<typeof import("@/typo/spaces")>()),
  keepTogether: (text: string) => text,
  shown: (_type: unknown, props: unknown) => props,
}));

// jsdom n'implemente pas matchMedia : par defaut, un ecran a souris (Entree envoie).
if (!("matchMedia" in window) || typeof window.matchMedia !== "function") {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}

// jsdom ne met rien en page : aucune taille ne change jamais.
if (!("ResizeObserver" in window)) {
  Object.defineProperty(window, "ResizeObserver", {
    writable: true,
    configurable: true,
    value: class {
      observe = () => undefined;
      unobserve = () => undefined;
      disconnect = () => undefined;
    },
  });
}

// Ni defilement.
Element.prototype.scrollIntoView = () => undefined;
