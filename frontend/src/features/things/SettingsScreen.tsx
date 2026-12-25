import { useQuery } from "@tanstack/react-query";
import { Bell, Brain, LogOut, ShieldCheck } from "lucide-react";

import { Badge, List, RowButton, RowLink } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { useSignOut } from "@/features/auth/useSignOut";
import { TopBar } from "@/features/chat/layout";
import { factsQuery } from "@/lib/queries";

/** Réglages : les mêmes noms que les pages ouvertes, et se déconnecter à part. */
export function SettingsScreen() {
  const facts = useQuery(factsQuery);
  const signOut = useSignOut();
  const pending = facts.data?.filter((f) => f.status === "proposed").length ?? 0;
  return (
    <>
      <TopBar back={false} />
      <Page title="Réglages">
        <List>
          <RowLink
            to="/memoire"
            badge={{ kind: "project", icon: Brain }}
            detail={pending > 0 ? `${String(pending)} à confirmer` : undefined}
          >
            Mémoire
          </RowLink>
          <RowLink to="/notifications" badge={{ kind: "alert", icon: Bell }}>
            Notifications
          </RowLink>
          <RowLink to="/donnees" badge={{ kind: "revision", icon: ShieldCheck }}>
            Mes données
          </RowLink>
        </List>
        <List>
          <RowButton onClick={() => void signOut()}>
            <Badge kind="plain" icon={LogOut} />
            <span className="ml-0.5 text-ink">Se déconnecter</span>
          </RowButton>
        </List>
      </Page>
    </>
  );
}
