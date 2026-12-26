const NBSP = "\u00a0";

/** « mot » : l'espace intérieure ne se coupe plus en fin de ligne. De même avant : ; ? ! et dans « 1 h 30 ». */
export function keepTogether(text: string): string {
  return text.replace(/(?<=«) | (?=[»:;?!])|(?<=\d) (?=(?:h|min)\b)|(?<=\d h) (?=\d)/g, NBSP);
}

/** Du code ou une saisie : le texte y est exact, on n'y touche pas. */
const EXACT = new Set(["code", "pre", "kbd", "textarea", "option", "style", "script"]);

/**
 * Les enfants d'un élément, prêts à être affichés. Un composant en fonction reçoit son texte tel
 * quel : il est traité plus bas, dans l'élément qui l'affiche.
 */
export function shown(type: unknown, props: unknown): unknown {
  if (typeof type === "function" || (typeof type === "string" && EXACT.has(type)) || type === null) return props;
  const { children } = props as { children?: unknown };
  if (typeof children === "string") {
    const text = keepTogether(children);
    return text === children ? props : { ...(props as object), children: text };
  }
  if (Array.isArray(children) && children.some((child) => typeof child === "string")) {
    const list: unknown[] = children;
    return { ...(props as object), children: list.map((child) => (typeof child === "string" ? keepTogether(child) : child)) };
  }
  return props;
}
