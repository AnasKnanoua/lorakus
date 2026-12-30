import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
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
