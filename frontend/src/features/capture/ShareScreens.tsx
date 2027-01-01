import { useQueryClient } from "@tanstack/react-query";
import { Link, useRouter } from "@tanstack/react-router";
import { useEffect, useState, type ReactNode } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { meQuery } from "@/lib/queries";

import { lastShare } from "./share";

/** Une phrase, et un bouton sous le pouce : l'application n'a pas pu s'ouvrir sur une page. */
function Stopped({ title, children, action }: { title: string; children: ReactNode; action: ReactNode }) {
  return (
    <main className="mx-auto flex h-dvh max-w-lg flex-col justify-end gap-6 px-5 pt-[max(1.25rem,env(safe-area-inset-top))] pb-[max(1.25rem,env(safe-area-inset-bottom))]">
      <div className="flex min-h-0 flex-col gap-3">
        <h1 className="text-2xl font-bold text-balance">{title}</h1>
        {children}
      </div>
      <div className="flex shrink-0 justify-end">{action}</div>
    </main>
  );
}

/** Le serveur n'a pas répondu à l'ouverture (router.tsx), et rien ne disait qui est connecté. */
export class UnreachableError extends Error {}

/**
 * L'application ne peut pas s'afficher : le serveur ne répond pas, sinon c'est une panne de la page.
 * Un partage en attente est montré : il n'est pas perdu.
 */
export function StoppedScreen({ error }: { error: unknown }) {
  const offline = error instanceof UnreachableError;
  const router = useRouter();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  // `undefined` : pas encore lu. Tout s'affiche d'un coup, rien ne glisse.
  const [shared, setShared] = useState<string | null>();
  useEffect(() => {
    void lastShare().then(setShared);
  }, []);

  async function retry() {
    setBusy(true);
    try {
      await queryClient.query(meQuery);
      await router.invalidate();
    } catch {
      // Toujours pas : la page reste, sans clignoter.
    } finally {
      setBusy(false);
    }
  }

  if (shared === undefined) return null;
  return (
    <Stopped
      title={offline ? "Lorakus ne répond pas" : "La page n'a pas pu s'afficher"}
      action={
        <Button className="min-w-38" disabled={busy} onClick={() => void retry()}>
          Réessayer
        </Button>
      }
    >
      <p className="text-ink-muted">
        {shared !== null && "Ton partage est gardé sur ce téléphone. "}
        {offline ? "Vérifie ta connexion, puis réessaie." : "Réessaie."}
      </p>
      {shared !== null && (
        <p tabIndex={0} className="min-h-20 overflow-y-auto rounded-field bg-soft px-4 py-3 text-lg leading-7 [overflow-wrap:anywhere]">
          {shared}
        </p>
      )}
    </Stopped>
  );
}

/**
 * Le partage n'a pas été gardé : le service worker n'était pas encore actif (premier passage, ou
 * données du navigateur effacées), ou il n'y avait ni texte ni lien. Cette page l'installe : le
 * suivant passera.
 */
export function MissedShareScreen() {
  return (
    <Stopped
      title="Ton partage n'est pas arrivé"
      action={
        <Link to="/" className={buttonVariants()}>
          Ouvrir Lorakus
        </Link>
      }
    >
      <p className="text-ink-muted">Rien n'a été noté. Partage-le encore une fois.</p>
      <p className="text-ink-muted">Lorakus prend les textes et les liens, pas les images.</p>
    </Stopped>
  );
}
