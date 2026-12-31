import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { setFreeTimeInvites, setPlannedStarts } from "@/api/account";
import { ApiError } from "@/api/client";
import { registerDevice, removeDevice, sendTestNotification, type PushDevice } from "@/api/notifications";
import { Button } from "@/components/ui/button";
import { Card, Group, List, Row, RowButton, RowSwitch } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Placeholder } from "@/components/ui/placeholder";
import { TopBar } from "@/features/chat/layout";
import {
  PushPermissionError,
  currentSubscription,
  deviceLabel,
  pushSupport,
  subscribeThisDevice,
  type PushSupport,
} from "@/lib/push";
import { accountSettingsQuery, pushQuery, telegramQuery } from "@/lib/queries";

import { TelegramSection } from "./TelegramSection";

function shortDate(iso: string): string {
  return new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long" }).format(new Date(iso));
}

interface Notice {
  kind: "status" | "alert";
  text: string;
}

/**
 * Page « Notifications » (P5, ADR 0042), depuis le pied de la barre latérale. Dit en clair
 * quand Lorakus peut te notifier, active les notifications sur CET appareil, liste les
 * appareils abonnés (nom et service, jamais l'adresse d'abonnement) et envoie un test.
 */
export function NotificationsScreen() {
  const push = useQuery(pushQuery);
  const account = useQuery(accountSettingsQuery);
  const telegram = useQuery(telegramQuery);
  const queryClient = useQueryClient();
  const [support] = useState<PushSupport>(() => pushSupport());
  const [thisEndpoint, setThisEndpoint] = useState<string | null | undefined>(support === "supported" ? undefined : null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const choice = useMutation({
    mutationFn: ({ save, on }: { save: typeof setPlannedStarts; on: boolean }) => save(on),
    onMutate: () => {
      setNotice(null);
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(accountSettingsQuery.queryKey, saved);
    },
    onError: () => {
      setNotice({ kind: "alert", text: "Ton choix n'a pas pu être enregistré. Réessaie." });
    },
  });

  useEffect(() => {
    if (support !== "supported") return;
    void currentSubscription()
      .then((subscription) => {
        setThisEndpoint(subscription?.endpoint ?? null);
      })
      .catch(() => {
        setThisEndpoint(null);
      });
  }, [support]);

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ["notifications", "push"] });
  }

  async function enable(publicKey: string) {
    setBusy(true);
    setNotice(null);
    try {
      const subscription = await subscribeThisDevice(publicKey);
      await registerDevice(subscription, deviceLabel());
      setThisEndpoint(subscription.endpoint);
      await refresh();
      setNotice({ kind: "status", text: "Notifications activées sur cet appareil." });
    } catch (error) {
      setNotice({
        kind: "alert",
        text:
          error instanceof PushPermissionError
            ? "Tu as refusé les notifications : autorise-les dans les réglages du navigateur pour ce site."
            : error instanceof ApiError && error.status === 409
              ? "Trop d'appareils abonnés : retire-en un avant d'ajouter celui-ci."
              : "L'activation a échoué. Réessaie.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function forget(device: PushDevice) {
    setNotice(null);
    try {
      await removeDevice(device.id);
      await refresh();
    } catch {
      setNotice({ kind: "alert", text: "L'appareil n'a pas pu être retiré. Réessaie." });
    }
  }

  async function test() {
    setNotice(null);
    try {
      await sendTestNotification();
      setNotice({ kind: "status", text: "Notification de test envoyée : elle arrive dans la minute." });
    } catch {
      setNotice({ kind: "alert", text: "Le test n'a pas pu être envoyé. Réessaie." });
    }
  }

  const data = push.data;
  // Tout arrive ensemble : aucune partie n'en pousse une autre.
  const waiting = push.isPending || account.isPending || telegram.isPending || thisEndpoint === undefined;
  if (waiting) {
    return (
      <>
        <TopBar back={false} />
        <Page title="Notifications">
          <Placeholder className="h-80" />
        </Page>
      </>
    );
  }
  return (
    <>
      <TopBar back={false} />
      <Page title="Notifications">
        {push.isError ? (
          <p role="alert" className="text-danger">
            Impossible de charger tes appareils. Réessaie dans un instant.
          </p>
        ) : (
          <>
            <Group title="Cet appareil">
              {!data?.available || !data.public_key ? (
                <Card>Les notifications ne sont pas disponibles sur ce serveur.</Card>
              ) : support === "unsupported" ? (
                <Card>
                  Ce navigateur ne sait pas recevoir de notifications. Sur un iPhone, ajoute d'abord Lorakus à
                  l'écran d'accueil.
                </Card>
              ) : support === "denied" ? (
                <Card>Les notifications sont bloquées pour ce site : autorise-les dans les réglages du navigateur.</Card>
              ) : thisEndpoint !== null ? (
                <List>
                  <Row title="Cet appareil est abonné aux notifications." />
                  {/* Le serveur oublie un abonnement que le navigateur a retiré : le renvoyer. */}
                  <RowButton
                    disabled={busy}
                    onClick={() => {
                      if (data.public_key) void enable(data.public_key);
                    }}
                  >
                    Réenregistrer cet appareil
                  </RowButton>
                </List>
              ) : (
                <Card className="flex flex-col gap-4 p-5">
                  <p>Cet appareil ne reçoit pas encore les notifications.</p>
                  <Button
                    disabled={busy}
                    onClick={() => {
                      if (data.public_key) void enable(data.public_key);
                    }}
                  >
                    <BellRing aria-hidden="true" />
                    Activer sur cet appareil
                  </Button>
                </Card>
              )}
            </Group>

            <Group title="Appareils">
              {data?.devices.length ? (
                <List label="Appareils">
                  {data.devices.map((device) => (
                    <Row
                      key={device.id}
                      title={device.label}
                      detail={
                        device.last_success_at
                          ? `Dernière notification le ${shortDate(device.last_success_at)}`
                          : "Aucune notification reçue pour l'instant"
                      }
                      action={
                        <Button
                          variant="quiet"
                          size="icon"
                          aria-label={`Retirer ${device.label}`}
                          onClick={() => void forget(device)}
                        >
                          <Trash2 aria-hidden="true" />
                        </Button>
                      }
                    />
                  ))}
                  <RowButton onClick={() => void test()}>Envoyer une notification de test</RowButton>
                </List>
              ) : (
                <Card className="text-ink-muted">Aucun appareil.</Card>
              )}
            </Group>
          </>
        )}
        {account.data && <TelegramSection timeZone={account.data.timezone} />}
        {notice && (
          <p role={notice.kind} className={notice.kind === "alert" ? "text-danger" : undefined}>
            {notice.text}
          </p>
        )}

        <Group title="Quand Lorakus te prévient">
          {account.data && (
            <List>
              <RowSwitch
                title="Au début de chaque tâche prévue"
                checked={account.data.planned_starts}
                disabled={choice.isPending}
                onChange={(on) => {
                  choice.mutate({ save: setPlannedStarts, on });
                }}
              />
              <RowSwitch
                title="Quand tu as du temps libre"
                checked={account.data.free_time_invites}
                disabled={choice.isPending}
                onChange={(on) => {
                  choice.mutate({ save: setFreeTimeInvites, on });
                }}
              />
            </List>
          )}
          <Card className="mt-2.5 flex flex-col gap-3">
            <p>
              Du temps libre, un jour sans journée acceptée : Lorakus te propose une seule chose à commencer. Entre 10 h
              et 21 h, trois fois au plus.
            </p>
            <p>
              Un autre rappel apparaît d'abord dans <strong className="font-semibold">Ma journée</strong>. Une notification
              ne part que s'il n'a pas été vu : après 24 heures, 3 heures si l'échéance approche, tout de suite si le
              temps manque. Une seule fois par rappel, et une fois de plus à chaque « Plus tard ». Seul le rappel de
              révision part à l'heure que tu as choisie, sans ce délai.
            </p>
            <p>
              Elle peut arriver à toute heure, même la nuit ou pendant un cours. Trois par jour au plus, sans compter les
              rappels critiques, ceux que tu as demandés et les deux réglages ci-dessus.
            </p>
          </Card>
        </Group>
      </Page>
    </>
  );
}
