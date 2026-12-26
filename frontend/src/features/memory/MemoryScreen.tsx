import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Search } from "lucide-react";
import { useDeferredValue, useState } from "react";

import {
  CATEGORIES,
  CATEGORY_LABELS,
  confirmFact,
  deleteFact,
  forgetAll,
  rejectFact,
  setProposalsEnabled,
  updateFact,
  type Fact,
} from "@/api/memory";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, Group, List, RowButton, RowOpen, RowSwitch } from "@/components/ui/list";
import { Page } from "@/components/ui/page";
import { Sheet, SheetFor } from "@/components/ui/sheet";
import { ConfirmDialog } from "@/features/chat/ConfirmDialog";
import { TopBar } from "@/features/chat/layout";
import { factsQuery, memorySearchQuery, memorySettingsQuery } from "@/lib/queries";
import { useDebouncedValue } from "@/lib/useDebouncedValue";

import { FactEditor, messageFor } from "./FactEditor";

// Souvenirs « proches par le sens » affichés au plus sous les résultats exacts : la recherche
// classe sans seuil (similarités tassées, ADR 0007), on ne montre donc que la tête.
const RELATED_MAX = 3;
/** Jusque-là, tout se voit d'un coup d'œil : pas de champ de recherche. */
const FEW = 8;

/** Normalise pour la recherche : casse et accents ignorés (« etudes » trouve « Études »). */
function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/**
 * Page Mémoire (D-AC) : ce qui attend une réponse d'abord, puis les souvenirs, un par ligne, rangés
 * par catégorie. En toucher un l'ouvre (corriger, supprimer) ; « Souvenir », le bouton de la page,
 * en ajoute un (AddFact). Les réglages sont en bas.
 */
export function MemoryScreen() {
  const facts = useQuery(factsQuery);
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [shown, setShown] = useState<Fact | null>(null);
  const search = fold(useDeferredValue(query).trim());
  // Recherche par le sens (PR 37b) : au serveur seulement après une pause de frappe, dès
  // 3 caractères. Elle complète la recherche exacte, instantanée, faite ici.
  const settled = useDebouncedValue(query.trim());
  const semantic = useQuery({ ...memorySearchQuery(settled), enabled: settled.length >= 3 });

  const close = () => {
    setShown(null);
  };
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["memory"] });
  const pending = facts.data?.filter((f) => f.status === "proposed") ?? [];
  const known = facts.data?.filter((f) => f.status === "verified") ?? [];
  const found = known.filter((f) => fold(f.content).includes(search));
  const related =
    search.length >= 3 && fold(settled) === search
      ? (semantic.data ?? []).filter((f) => !found.some((g) => g.id === f.id)).slice(0, RELATED_MAX)
      : [];
  const list = (label: string, items: Fact[]) => (
    <List label={label}>
      {items.map((fact) => (
        <RowOpen
          key={fact.id}
          onClick={() => {
            setShown(fact);
          }}
        >
          {fact.content}
        </RowOpen>
      ))}
    </List>
  );

  return (
    <>
      <TopBar back={false} />
      <Page title="Mémoire" lead="Seuls les souvenirs que tu confirmes servent à Lorakus.">
        {facts.isPending ? (
          <p className="text-ink-muted" aria-busy="true">
            Chargement…
          </p>
        ) : facts.isError ? (
          <p role="alert" className="text-danger">
            Impossible de charger la mémoire. Réessaie plus tard.
          </p>
        ) : (
          <>
            {pending.length > 0 && (
              <Group title="À confirmer">
                <ul aria-label="À confirmer" className="flex flex-col gap-3">
                  {pending.map((fact) => (
                    <Proposal key={fact.id} fact={fact} onDone={refresh} />
                  ))}
                </ul>
              </Group>
            )}
            {known.length > FEW && (
              <label className="relative block">
                <span className="sr-only">Rechercher dans la mémoire</span>
                <Search
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-4 size-5.5 -translate-y-1/2 text-ink-muted"
                />
                <Input
                  type="search"
                  enterKeyHint="search"
                  value={query}
                  placeholder="Rechercher"
                  className="pl-12"
                  onChange={(event) => {
                    setQuery(event.target.value);
                  }}
                />
              </label>
            )}
            {known.length === 0 ? (
              <p className="px-4 text-ink-muted">Aucun souvenir. Parle de toi à Lorakus, ou ajoutes-en un.</p>
            ) : search ? (
              <>
                {found.length > 0 && list("Résultats", found)}
                {found.length === 0 && related.length === 0 && (
                  <p className="px-4 text-ink-muted">Aucun souvenir ne correspond.</p>
                )}
                {related.length > 0 && (
                  <Group title="Proches par le sens">{list("Proches par le sens", related)}</Group>
                )}
              </>
            ) : (
              CATEGORIES.filter((c) => known.some((f) => f.category === c)).map((c) => (
                <Group key={c} title={CATEGORY_LABELS[c]}>
                  {list(
                    CATEGORY_LABELS[c],
                    known.filter((f) => f.category === c),
                  )}
                </Group>
              ))
            )}
            <MemorySettings empty={facts.data.length === 0} onDone={refresh} />
          </>
        )}
        <SheetFor value={shown} onClose={close}>
          {(fact) => (
            <FactSheet
              fact={fact}
              onDone={() => {
                close();
                void refresh();
              }}
            />
          )}
        </SheetFor>
      </Page>
    </>
  );
}

/** Un souvenir proposé : ce que Lorakus a compris, ce que l'utilisateur a dit, et sa réponse. */
function Proposal({ fact, onDone }: { fact: Fact; onDone: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = (action: () => Promise<void>) => {
    setError(null);
    action()
      .then(onDone)
      .catch((cause: unknown) => {
        setError(messageFor(cause));
      });
  };
  return (
    <li>
      <Card>
        <p className="font-medium [overflow-wrap:anywhere]">{fact.content}</p>
        {fact.evidence && (
          <p className="mt-1 line-clamp-3 text-sm text-ink-muted">
            Tu as dit : «&nbsp;{fact.evidence}&nbsp;»
          </p>
        )}
        <div className="mt-3 flex flex-wrap gap-1.5">
          <Button
            size="sm"
            onClick={() => {
              run(() => confirmFact(fact.id));
            }}
          >
            Confirmer
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              setEditing(true);
            }}
          >
            Corriger
          </Button>
          <Button
            size="sm"
            variant="quiet"
            onClick={() => {
              run(() => rejectFact(fact.id));
            }}
          >
            Refuser
          </Button>
        </div>
        {error && (
          <p role="alert" className="mt-2 text-sm text-danger">
            {error}
          </p>
        )}
      </Card>
      <Dialog.Root open={editing} onOpenChange={setEditing}>
        <Sheet title="Corriger le souvenir" hideTitle>
          <FactEditor
            initialContent={fact.content}
            initialCategory={fact.category}
            submitLabel="Confirmer"
            onSubmit={async (content, category) => {
              await confirmFact(fact.id, content, category);
              setEditing(false);
              await onDone();
            }}
          />
          {fact.from_conversation && (
            <Link
              to="/c/$conversationId"
              params={{ conversationId: fact.from_conversation }}
              className="mt-2.5 flex min-h-12 items-center justify-center font-semibold text-accent"
            >
              Voir la conversation
            </Link>
          )}
        </Sheet>
      </Dialog.Root>
    </li>
  );
}

function FactSheet({ fact, onDone }: { fact: Fact; onDone: () => void }) {
  const [deleting, setDeleting] = useState(false);
  return (
    <Sheet title="Modifier le souvenir" hideTitle>
      <FactEditor
        initialContent={fact.content}
        initialCategory={fact.category}
        submitLabel="Enregistrer"
        onSubmit={async (content, category) => {
          await updateFact(fact.id, content, category);
          onDone();
        }}
      />
      <Button
        variant="danger-quiet"
        className="mt-2.5 w-full"
        onClick={() => {
          setDeleting(true);
        }}
      >
        Supprimer
      </Button>
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Supprimer ce souvenir ?"
        description={`« ${fact.content} » sera effacé définitivement.`}
        confirmLabel="Supprimer"
        onConfirm={async () => {
          await deleteFact(fact.id);
          onDone();
        }}
      />
    </Sheet>
  );
}

/** Proposer des souvenirs ou non, et tout oublier : une question, sans mot de passe (PR 62). */
function MemorySettings({ empty, onDone }: { empty: boolean; onDone: () => Promise<void> }) {
  const setting = useQuery(memorySettingsQuery);
  const queryClient = useQueryClient();
  const [failed, setFailed] = useState(false);
  const [forgetting, setForgetting] = useState(false);
  return (
    <Group
      title="Réglages de la mémoire"
      help="Lorakus relit tes messages, jamais ses réponses, et te propose cinq souvenirs au plus."
    >
      <List>
        <RowSwitch
          title="Proposer des souvenirs après mes conversations"
          checked={setting.data ?? true}
          disabled={setting.isPending}
          onChange={(next) => {
            setFailed(false);
            setProposalsEnabled(next)
              .then(() => queryClient.invalidateQueries({ queryKey: ["memory", "settings"] }))
              .catch(() => {
                setFailed(true);
              });
          }}
        />
        <RowButton
          tone="danger"
          disabled={empty}
          onClick={() => {
            setForgetting(true);
          }}
        >
          Tout oublier
        </RowButton>
      </List>
      {failed && (
        <p role="alert" className="px-4 pt-2.5 text-sm text-danger">
          Le réglage n'a pas été enregistré.
        </p>
      )}
      <ConfirmDialog
        open={forgetting}
        onOpenChange={setForgetting}
        title="Tout oublier ?"
        description="Tous les souvenirs, confirmés ou proposés, seront effacés définitivement."
        confirmLabel="Tout oublier"
        failure="L'opération a échoué. Réessaie."
        onConfirm={async () => {
          await forgetAll();
          await onDone();
        }}
      />
    </Group>
  );
}
