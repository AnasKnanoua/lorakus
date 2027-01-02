import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ChevronDown, SquarePen } from "lucide-react";
import { useState } from "react";

import { deleteConversation, type ReplyStatus } from "@/api/assistant";
import type { Waiting } from "@/api/tools";
import { Button, buttonVariants } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { cn } from "@/lib/cn";
import { conversationQuery, waitingQuery } from "@/lib/queries";
import { displayTitle } from "@/lib/titles";
import { touchScreen } from "@/lib/touch";

import { Composer } from "./Composer";
import { ConfirmDialog } from "./ConfirmDialog";
import { TopBar } from "./layout";
import { AssistantMessage, UserMessage } from "./MessageItem";
import { MessageList } from "./MessageList";
import { startReply, useBudgetWarning, useLiveTurn, withoutLiveTurn } from "./replies";

function asStatus(value: string): ReplyStatus {
  return value === "interrupted" || value === "fallback" ? value : "ok";
}

/** Ce qu'il a dicté ici et pas confirmé part avec la conversation : le dire avant (D-AR). */
function refused(waiting: Waiting | undefined, conversationId: string): string {
  const unknown = " Ce qui y attend ta confirmation sera refusé.";
  if (!waiting) return unknown; // liste pas encore lue, ou illisible
  const count = waiting.lines.filter((line) => line.origin === `conversation:${conversationId}`).length;
  if (waiting.more > 0) return unknown;
  if (count === 0) return "";
  return count === 1 ? " 1 chose à confirmer sera refusée." : ` ${String(count)} choses à confirmer seront refusées.`;
}

export function ConversationScreen() {
  const { conversationId } = useParams({ from: "/app/c/$conversationId" });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const conversation = useQuery(conversationQuery(conversationId));
  const live = useLiveTurn(conversationId);
  const budgetWarning = useBudgetWarning();
  const busy = live?.status === "streaming";
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const waiting = useQuery({ ...waitingQuery, enabled: open });
  const title = displayTitle(conversation.data?.title ?? "");

  async function remove() {
    await deleteConversation(conversationId);
    queryClient.removeQueries({ queryKey: ["assistant", "conversation", conversationId] });
    await queryClient.invalidateQueries({ queryKey: ["assistant", "conversations"] });
    void queryClient.invalidateQueries({ queryKey: ["tools"] });
    await navigate({ to: "/discussions" });
  }

  // Une relecture ratee (reseau) ne cache pas la conversation deja affichee.
  if (conversation.isError && !conversation.data) {
    return (
      <div className="flex flex-1 flex-col">
        <TopBar />
        <div className="mx-auto max-w-md px-6 py-16 text-center">
          <h1 className="text-xl font-semibold">Conversation introuvable</h1>
          <p className="mt-2 text-ink-muted">Elle a peut-être été supprimée.</p>
        </div>
      </div>
    );
  }

  // Sans doublon : le tour en direct affiche deja son message et sa reponse.
  const messages = withoutLiveTurn(conversation.data?.messages ?? [], live);
  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <TopBar>
        {/* Le titre ouvre ce qu'on peut faire de la conversation : une icône de moins à l'écran. */}
        {title && (
          <h1 className="min-w-0">
            <button
              type="button"
              aria-haspopup="dialog"
              className="flex h-12 max-w-full items-center gap-1 rounded-full pr-2 font-semibold"
              onClick={() => {
                setOpen(true);
              }}
            >
              <span className="truncate">{title}</span>
              <ChevronDown aria-hidden="true" className="size-5 shrink-0 text-ink-muted" />
            </button>
          </h1>
        )}
      </TopBar>

      {budgetWarning && (
        <p role="status" className="mx-auto mb-2 w-fit rounded-full bg-notice-soft px-4 py-1.5 text-center text-sm text-notice">
          Tu as utilisé 80 % du budget d'IA de ce mois.
        </p>
      )}

      <MessageList
        busy={busy}
        after={
          <Link
            to="/nouvelle"
            className={buttonVariants({ variant: "secondary", size: "sm", className: cn("lg:hidden", busy && "invisible") })}
          >
            <SquarePen aria-hidden="true" />
            Nouvelle conversation
          </Link>
        }
      >
        {messages.map((m) =>
          m.role === "user" ? (
            <UserMessage key={m.id} text={m.content} />
          ) : (
            <AssistantMessage
              key={m.id}
              text={m.content}
              status={asStatus(m.status)}
              actions={m.actions}
              conversationId={conversationId}
              messageId={m.id}
            />
          ),
        )}
        {live && live.status !== "error" && (
          <>
            <UserMessage text={live.user} />
            <AssistantMessage
              text={live.assistant}
              status={live.status}
              writing={live.status === "streaming"}
              actions={live.actions}
              conversationId={conversationId}
            />
          </>
        )}
        {live?.status === "error" && (
          <p role="alert" className="rounded-card bg-danger-soft p-4 text-danger">
            La réponse n'est pas arrivée. Vérifie ta connexion. Ton message est ci-dessus s'il a été enregistré.
          </p>
        )}
      </MessageList>

      <Composer
        onSend={(text) => void startReply(queryClient, conversationId, text)}
        busy={busy}
        autoFocus={!touchScreen()} // au doigt, le clavier cacherait ce qu'on vient lire
      />

      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Sheet title={title}>
          <Button
            variant="danger-quiet"
            className="mt-4 w-full"
            onClick={() => {
              setConfirming(true);
            }}
          >
            Supprimer la conversation
          </Button>
          <ConfirmDialog
            open={confirming}
            onOpenChange={setConfirming}
            title="Supprimer cette conversation ?"
            description={`Elle sera effacée définitivement, avec tous ses messages.${refused(waiting.data, conversationId)}`}
            confirmLabel="Supprimer"
            onConfirm={remove}
          />
        </Sheet>
      </Dialog.Root>
    </div>
  );
}
