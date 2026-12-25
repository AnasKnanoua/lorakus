import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Fragment } from "react";

import { markConsulted } from "@/api/preparations";
import { Button } from "@/components/ui/button";
import { Card, Group } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { TopBar } from "@/features/chat/layout";
import { morningQuery } from "@/lib/queries";

/**
 * Résumé du matin : le briefing préparé par le Sergent (P5, ADR 0042), un titre par partie. Le
 * serveur le refait tant qu'il n'est pas lu ; « J'ai lu » le retire et ramène à Mes choses.
 */
export function MorningScreen() {
  const morning = useQuery(morningQuery);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const read = useMutation({
    mutationFn: async (ids: string[]) => {
      await Promise.all(ids.map(markConsulted));
    },
    onSuccess: async () => {
      await navigate({ to: "/" });
      await queryClient.invalidateQueries({ queryKey: ["preparations"] });
    },
  });
  const summaries = morning.data ?? [];
  return (
    <>
      <TopBar back={false} />
      <Page title="Résumé du matin" {...(summaries[0] ? { lead: summaries[0].title } : {})}>
        {summaries.map((summary, i) => (
          <Fragment key={summary.id}>
            {i > 0 && <p className="text-ink-muted">{summary.title}</p>}
            {summary.sections.map((section) => (
              <Group key={section.heading} title={section.heading}>
                <Card>
                  <ul className="flex flex-col gap-2.5">
                    {section.lines.map((line, index) => (
                      <li key={`${String(index)}-${line}`} className="[overflow-wrap:anywhere]">
                        {line}
                      </li>
                    ))}
                  </ul>
                </Card>
              </Group>
            ))}
          </Fragment>
        ))}
        {summaries.length > 0 && (
          <Button
            disabled={read.isPending}
            onClick={() => {
              read.mutate(summaries.map((s) => s.id));
            }}
          >
            J'ai lu
          </Button>
        )}
        {read.isError && (
          <p role="alert" className="text-sm text-danger">
            Ça n'a pas marché. Réessaie.
          </p>
        )}
        {morning.data?.length === 0 && <p className="text-ink-muted">Rien à lire pour l'instant.</p>}
        {morning.isError && !morning.data && (
          <p role="alert" className="text-danger">
            Le résumé n'a pas pu être lu. Vérifie ta connexion.
          </p>
        )}
      </Page>
    </>
  );
}
