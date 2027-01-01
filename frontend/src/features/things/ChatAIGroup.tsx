import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { setChatAI, type ChatAI } from "@/api/account";
import { Group, List, RowChoice } from "@/components/ui/list";
import { untilTime } from "@/lib/format";
import { accountSettingsQuery, chatAIQuery } from "@/lib/queries";

function claudeDetail(state: ChatAI, timeZone?: string): string {
  switch (state.my_claude) {
    case "connected":
      return "connecté";
    case "untried":
      return "pas encore essayé";
    case "limited":
      return state.limited_until ? `limite atteinte ${untilTime(state.limited_until, timeZone)}` : "limite atteinte";
    case "reconnect":
      return "à reconnecter";
    case "down":
      return "n'a pas répondu au dernier message";
    case "absent":
      return "pas encore installé";
    case "paused":
      return "en pause";
  }
}

function keyDetail(state: ChatAI): string {
  switch (state.api_key) {
    case "ready":
      return state.choice === "my_claude" && state.answering === "api_key" && state.my_claude !== "absent"
        ? "répond en attendant"
        : "payée à l'usage";
    case "capped":
      return "plafond du mois atteint";
    case "absent":
      return "pas de clé";
    case "paused":
      return "en pause";
  }
}

/** Qui répond dans le chat (ADR 0047). La coche dit qui répond au prochain message, d'après le
 * dernier : un choix connu pour ne pas marcher n'est jamais coché, son état dit pourquoi. */
export function ChatAIGroup() {
  const queryClient = useQueryClient();
  const { data, isError } = useQuery(chatAIQuery);
  const timeZone = useQuery(accountSettingsQuery).data?.timezone;
  const choose = useMutation({
    mutationFn: setChatAI,
    onSuccess: (saved) => {
      queryClient.setQueryData(chatAIQuery.queryKey, saved);
    },
  });
  const unknown = isError ? "état indisponible" : null;
  return (
    <Group
      title="Qui répond"
      help={choose.isError && <p role="alert">Ton choix n'a pas pu être enregistré. Réessaie.</p>}
    >
      <List label="Qui répond">
        <RowChoice
          title="Mon Claude"
          detail={data ? claudeDetail(data, timeZone) : unknown}
          active={data?.answering === "my_claude"}
          disabled={!data || data.my_claude === "absent" || choose.isPending}
          onChoose={() => {
            choose.mutate("my_claude");
          }}
        />
        <RowChoice
          title="Clé API"
          detail={data ? keyDetail(data) : unknown}
          active={data?.answering === "api_key"}
          disabled={!data || data.api_key === "absent" || choose.isPending}
          onChoose={() => {
            choose.mutate("api_key");
          }}
        />
      </List>
    </Group>
  );
}
