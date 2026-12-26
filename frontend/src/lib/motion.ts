/** « Réduire les animations » est-il demandé par le système ? (docs/frontend.md, « Mouvement ») */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
