import { useQueryClient } from "@tanstack/react-query";
import { Download, Trash2 } from "lucide-react";
import { useId, useState } from "react";

import { reauthenticate } from "@/api/auth";
import { deleteAllConversations, exportMyData, saveFile } from "@/api/data";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Group, List, RowButton } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { cn } from "@/lib/cn";

type Action = "export" | "delete";

interface Notice {
  kind: "status" | "alert";
  text: string;
}

/**
 * Page « Mes données » (PR 41, docs/frontend.md) : emporter tout ce que Lorakus garde sur toi,
 * ou effacer toutes tes conversations. L'export demande une preuve d'identité récente : si elle
 * manque, un petit formulaire apparaît dans la page et relance l'export. La suppression se
 * confirme par « Supprimer toutes les conversations ? », sans mot de passe (PR 62).
 */
export function DataScreen() {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState<Action | null>(null);
  const [needsProof, setNeedsProof] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  /** Lance l'action ; renvoie faux si une preuve d'identite est d'abord necessaire. */
  async function run(action: Action): Promise<boolean> {
    setBusy(action);
    setNotice(null);
    try {
      if (action === "export") {
        const file = await exportMyData();
        if (file === "reauth") {
          setNeedsProof(true);
          return false;
        }
        saveFile(file);
        setNeedsProof(false);
        setNotice({ kind: "status", text: `Export téléchargé : ${file.filename}` });
      } else {
        const deleted = await deleteAllConversations();
        await queryClient.invalidateQueries({ queryKey: ["assistant"] });
        void queryClient.invalidateQueries({ queryKey: ["tools"] });
        setNotice({
          kind: "status",
          text:
            deleted === 0
              ? "Aucune conversation à supprimer."
              : `${deleted} conversation${deleted > 1 ? "s" : ""} supprimée${deleted > 1 ? "s" : ""}.`,
        });
      }
      return true;
    } catch {
      setNotice({ kind: "alert", text: "L'opération a échoué. Réessaie." });
      return true;
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <TopBar back={false} />
      <Page title="Mes données" lead="Tout ce que Lorakus garde sur toi, à emporter ou à effacer.">
        {/* Zone deja presente quand le message arrive : un lecteur d'ecran l'annonce. */}
        <div aria-live="polite" className={cn(!notice && "-mb-7")}>
          {notice && (
            <p
              role={notice.kind}
              className={cn(
                "rounded-card px-4 py-3.5",
                notice.kind === "alert" ? "bg-danger-soft text-danger" : "bg-accent-soft text-ink",
              )}
            >
              {notice.text}
            </p>
          )}
        </div>

        {needsProof && (
          <IdentityProof
            onCancel={() => {
              setNeedsProof(false);
            }}
            onProven={() => run("export")}
          />
        )}

        <Group
          title="Exporter mes données"
          help="Un fichier JSON : compte, souvenirs, conversations, consommation d'IA et journal de sécurité. Aucun mot de passe ni secret."
        >
          <List>
            <RowButton
              disabled={busy !== null}
              onClick={() => {
                void run("export");
              }}
            >
              <Download aria-hidden="true" />
              Télécharger
            </RowButton>
          </List>
        </Group>

        <Group
          title="Supprimer toutes les conversations"
          help="Messages et cartes en attente compris. Tes souvenirs restent : ils se gèrent dans la page Mémoire."
        >
          <List>
            <RowButton
              tone="danger"
              disabled={busy !== null}
              onClick={() => {
                setConfirming(true);
              }}
            >
              <Trash2 aria-hidden="true" />
              Tout supprimer
            </RowButton>
          </List>
        </Group>

        <ConfirmDialog
          open={confirming}
          onOpenChange={setConfirming}
          title="Supprimer toutes les conversations ?"
          description="Toutes tes conversations et leurs messages seront effacés définitivement. Ce qui attend ta confirmation sera refusé. Tes souvenirs ne changent pas."
          confirmLabel="Supprimer"
          onConfirm={async () => {
            await run("delete");
          }}
        />
      </Page>
    </>
  );
}

/** Preuve d'identite avant l'export : mot de passe, et code si la double authentification est active. */
function IdentityProof({
  onCancel,
  onProven,
}: {
  onCancel: () => void;
  onProven: () => Promise<boolean>;
}) {
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const id = useId();

  return (
    <form
      aria-labelledby={`${id}-title`}
      className="flex flex-col gap-3 rounded-card bg-raised p-5"
      onSubmit={(event) => {
        event.preventDefault();
        setBusy(true);
        setError(null);
        void reauthenticate(password, code)
          .then(async (ok) => {
            if (!ok) {
              setError("Mot de passe ou code incorrect.");
              return;
            }
            await onProven();
          })
          .catch(() => {
            setError("L'opération a échoué. Réessaie.");
          })
          .finally(() => {
            setBusy(false);
          });
      }}
    >
      <h2 id={`${id}-title`} className="text-lg font-bold">
        Confirme ton identité
      </h2>
      <p className="text-ink-muted">
        L'export contient toutes tes données : redonne ton mot de passe pour le télécharger.
      </p>
      <label htmlFor={`${id}-password`} className="text-sm text-ink-muted">
        Mot de passe
      </label>
      <Input
        id={`${id}-password`}
        type="password"
        enterKeyHint="next"
        autoComplete="current-password"
        value={password}
        onChange={(event) => {
          setPassword(event.target.value);
        }}
      />
      <label htmlFor={`${id}-code`} className="text-sm text-ink-muted">
        Code de double authentification
      </label>
      <Input
        id={`${id}-code`}
        inputMode="numeric"
        autoComplete="one-time-code"
        value={code}
        onChange={(event) => {
          setCode(event.target.value);
        }}
      />
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="mt-2 grid grid-cols-2 gap-2.5">
        <Button variant="secondary" onClick={onCancel}>
          Annuler
        </Button>
        <Button type="submit" disabled={busy || !password}>
          Confirmer
        </Button>
      </div>
    </form>
  );
}
