import { useQuery } from "@tanstack/react-query";
import { Bell, Brain, Lightbulb, LogOut, ShieldCheck } from "lucide-react";

import { Badge, List, RowButton, RowLink } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { useSignOut } from "@/features/auth/useSignOut";
import { savePlace, usePlace } from "@/features/capture/place";
import { TopBar } from "@/features/chat/layout";
import { factsQuery } from "@/lib/queries";

import { ChatAIGroup } from "./ChatAIGroup";

/** Réglages : les mêmes noms que les pages ouvertes, qui répond dans le chat, puis le côté du bouton « Noter » (il se
 * déplace aussi par un appui long) et se déconnecter. */
export function SettingsScreen() {
  const facts = useQuery(factsQuery);
  const signOut = useSignOut();
  const place = usePlace();
  const pending = facts.data?.filter((f) => f.status === "proposed").length ?? 0;
  return (
    <>
      <TopBar back={false} />
      <Page title="Réglages">
        <List>
          <RowLink
            to="/memoire"
            badge={{ kind: "project", icon: Brain }}
            detail={pending > 0 ? `${String(pending)} à confirmer` : "ce que Lorakus sait de toi"}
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
        <ChatAIGroup />
        <List>
          <RowButton
            onClick={() => {
              savePlace({ left: !place.left, up: 0 });
            }}
          >
            <Badge kind="idea" icon={Lightbulb} />
            <span className="ml-0.5 text-ink">Bouton Noter</span>{" "}
            <span className="ml-auto text-sm font-normal text-ink-muted">{place.left ? "à gauche" : "à droite"}</span>
          </RowButton>
          <RowButton onClick={() => void signOut()}>
            <Badge kind="plain" icon={LogOut} />
            <span className="ml-0.5 text-ink">Se déconnecter</span>
          </RowButton>
        </List>
      </Page>
    </>
  );
}
