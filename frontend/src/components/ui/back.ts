/** Pas encore dans les types du DOM, ni dans tous les navigateurs. */
interface Watcher {
  onclose: (() => void) | null;
  destroy: () => void;
}

/**
 * Le geste « retour » du téléphone ferme ce qui est au-dessus, au lieu de changer de page
 * (CloseWatcher : Chrome). Le dernier posé répond le premier, une seule fois. Sans prise en charge,
 * rien ne change.
 */
export function onBack(close: () => void): () => void {
  const { CloseWatcher } = window as { CloseWatcher?: new () => Watcher };
  if (!CloseWatcher) return () => undefined;
  const watcher = new CloseWatcher();
  watcher.onclose = close;
  return () => {
    watcher.onclose = null;
    watcher.destroy();
  };
}
