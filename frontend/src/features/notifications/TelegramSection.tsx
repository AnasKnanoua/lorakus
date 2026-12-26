import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { newTelegramCode, setTelegramNotify, unlinkTelegram, type TelegramCode } from "@/api/telegram";
import { Button } from "@/components/ui/button";
import { Card, Group, List, Row, RowButton } from "@/components/ui/list";
import { clockTime } from "@/lib/format";
import { telegramQuery } from "@/lib/queries";

/**
 * Telegram (P5, PR 54), dans la page Notifications : envoyer ses idées au bot (elles arrivent
 * dans la boîte à idées), et, si on le veut, y recevoir aussi les rappels, sans aucun détail
 * (les serveurs de Telegram lisent les messages d'un bot).
 */
export function TelegramSection({ timeZone }: { timeZone: string }) {
  const [code, setCode] = useState<TelegramCode | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  // Tant qu'un code attend, on regarde toutes les 5 secondes si la liaison est faite ; plus une fois lié.
  const status = useQuery({
    ...telegramQuery,
    refetchInterval: (query) => (code && !query.state.data?.linked ? 5_000 : false),
  });
  const queryClient = useQueryClient();
  const notifyId = useId();
  const data = status.data;

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ["telegram"] });
  }

  async function run(action: () => Promise<unknown>, message: string) {
    setFailed(null);
    try {
      await action();
      await refresh();
    } catch {
      setFailed(message);
    }
  }

  if (!data) return null;
  const linked = data.linked;

  return (
    <Group title="Telegram">
      {!data.available ? (
        <Card>Le bot Telegram n'est pas configuré sur ce serveur.</Card>
      ) : linked ? (
        <List>
          <Row title="Ton compte Telegram est lié : envoie une idée au bot, elle arrive dans ta boîte." />
          <li className="relative before:absolute before:right-0 before:left-4 before:h-px before:bg-line">
            <label htmlFor={notifyId} className="flex min-h-15 cursor-pointer items-start gap-3.5 px-4 py-3.5">
              <input
                id={notifyId}
                type="checkbox"
                className="size-6 shrink-0 accent-[var(--accent)]"
                checked={data.notify}
                onChange={(event) => {
                  const next = event.target.checked;
                  void run(() => setTelegramNotify(next), "Ton choix n'a pas pu être enregistré. Réessaie.");
                }}
              />
              <span>
                <span className="font-medium">Recevoir aussi les rappels sur Telegram</span>
                <span className="mt-0.5 block text-sm text-ink-muted">
                  Sans aucun détail (« un rappel t'attend ») : les serveurs de Telegram lisent les messages d'un bot.
                </span>
              </span>
            </label>
          </li>
          <RowButton
            tone="danger"
            onClick={() => {
              setCode(null);
              void run(unlinkTelegram, "Le compte n'a pas pu être délié. Réessaie.");
            }}
          >
            Délier Telegram
          </RowButton>
        </List>
      ) : code ? (
        <Card className="flex flex-col gap-2 p-5">
          <p>Envoie ce code à ton bot Telegram :</p>
          <p className="font-mono text-2xl tracking-widest" aria-label={`Code ${code.code}`}>
            {code.code}
          </p>
          <p className="text-sm text-ink-muted">
            Valable jusqu'à {clockTime(code.expires_at, timeZone)}, une seule fois. La page se met à jour dès que
            c'est fait.
          </p>
        </Card>
      ) : (
        <Card className="flex flex-col gap-4 p-5">
          <p>Envoie tes idées à ton bot Telegram, en un message : elles arrivent dans ta boîte à idées.</p>
          <Button
            variant="secondary"
            onClick={() => {
              setFailed(null);
              void newTelegramCode()
                .then(setCode)
                .catch(() => {
                  setFailed("Le code n'a pas pu être créé. Réessaie.");
                });
            }}
          >
            Lier Telegram
          </Button>
        </Card>
      )}
      {failed && (
        <p role="alert" className="px-4 pt-2.5 text-sm text-danger">
          {failed}
        </p>
      )}
    </Group>
  );
}
