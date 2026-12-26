import { useEffect, useState } from "react";

/** Un clavier d'écran prend bien plus que ça ; la barre d'adresse du navigateur, bien moins. */
const KEYBOARD_SHARE = 0.25;

/**
 * Vrai quand le clavier du téléphone est ouvert. Aucun navigateur ne le dit : on compare la
 * hauteur visible à la plus grande déjà vue pour cette largeur. Le focus ne suffit pas : sur
 * Android, fermer le clavier laisse le champ sélectionné.
 */
export function useKeyboardOpen(): boolean {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport || !window.matchMedia("(pointer: coarse)").matches) return undefined;
    let width = 0;
    let tallest = 0;
    const update = () => {
      // Zoomer avec deux doigts réduit aussi la zone visible : l'échelle le corrige.
      const height = viewport.height * viewport.scale;
      if (window.innerWidth !== width) {
        width = window.innerWidth;
        tallest = 0;
      }
      tallest = Math.max(tallest, height);
      setOpen(height < tallest * (1 - KEYBOARD_SHARE));
    };
    update();
    viewport.addEventListener("resize", update);
    return () => {
      viewport.removeEventListener("resize", update);
    };
  }, []);
  return open;
}
