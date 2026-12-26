/** Écran qu'on touche du doigt : le clavier y prend la moitié de la place, on ne l'ouvre pas sans raison. */
export function touchScreen(): boolean {
  return window.matchMedia("(pointer: coarse)").matches;
}
