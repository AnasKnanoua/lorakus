import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { SquarePen } from "lucide-react";
import { useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { List, RowButton, RowLink } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { cn } from "@/lib/cn";
import { groupByRecency } from "@/lib/dates";
import { conversationsQuery } from "@/lib/queries";
import { displayTitle } from "@/lib/titles";

import { TopBar } from "./layout";

/** Conversations affichées d'abord ; « Afficher plus » en ajoute autant. */
const PAGE = 25;

/** Discuter (D-AC) : une nouvelle conversation d'abord, puis celles d'avant, par ancienneté. */
export function ConversationsScreen() {
  const conversations = useQuery(conversationsQuery);
  const [shown, setShown] = useState(PAGE);
  const all = conversations.data ?? [];
  return (
    <>
      <TopBar />
      <Page title="Discuter">
        <Link to="/nouvelle" className={cn(buttonVariants(), "w-full")}>
          <SquarePen aria-hidden="true" />
          Nouvelle conversation
        </Link>
        {groupByRecency(all.slice(0, shown), (c) => c.updated_at).map((group) => (
          <section key={group.label} aria-label={group.label}>
            <h2 className="-mt-1.5 pb-1 text-sm font-semibold text-ink-muted">{group.label}</h2>
            <List>
              {group.items.map((c) => (
                <RowLink key={c.id} to="/c/$conversationId" params={{ conversationId: c.id }}>
                  {displayTitle(c.title)}
                </RowLink>
              ))}
            </List>
          </section>
        ))}
        {all.length > shown && (
          <List>
            <RowButton
              onClick={() => {
                setShown((n) => n + PAGE);
              }}
            >
              Afficher plus ({all.length - shown})
            </RowButton>
          </List>
        )}
        {conversations.data?.length === 0 && (
          <p className="px-4 text-ink-muted">Aucune conversation pour l'instant.</p>
        )}
      </Page>
    </>
  );
}
