/**
 * Le stockage `caches` du navigateur, absent de jsdom : ce que le service worker et la page en
 * utilisent, dans l'ordre d'ajout comme le vrai. `full` : plus de place sur le téléphone ;
 * `broken` : le stockage ne se lit plus.
 */
export function fakeCaches() {
  const stores = new Map<string, Map<string, string>>();
  const href = (key: RequestInfo | URL) => new URL(key instanceof Request ? key.url : key, location.origin).href;
  const state = { full: false, broken: false };
  const open = (name: string) => {
    const store = stores.get(name) ?? new Map<string, string>();
    stores.set(name, store);
    return Promise.resolve({
      put: async (key: string, response: Response) => {
        if (state.full) throw new DOMException("plein", "QuotaExceededError");
        const body = await response.text();
        store.delete(href(key));
        store.set(href(key), body);
      },
      addAll: () => Promise.resolve(),
      match: (key: Request) => {
        if (state.broken) return Promise.reject(new DOMException("panne", "InvalidStateError"));
        const body = store.get(href(key));
        return Promise.resolve(body === undefined ? undefined : new Response(body));
      },
      keys: () => Promise.resolve([...store.keys()].map((url) => new Request(url))),
      delete: (key: Request) => Promise.resolve(store.delete(href(key))),
    });
  };
  return {
    state,
    /** Ce que contient encore le cache des partages. */
    shares: () => [...(stores.get("lorakus-shares")?.values() ?? [])],
    storage: {
      open,
      keys: () => Promise.resolve([...stores.keys()]),
      delete: (name: string) => Promise.resolve(stores.delete(name)),
      match: () => Promise.resolve(undefined),
    } as unknown as CacheStorage,
  };
}
