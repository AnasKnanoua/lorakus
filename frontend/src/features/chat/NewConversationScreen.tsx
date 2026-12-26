import { Link } from "@tanstack/react-router";
import { History } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { touchScreen } from "@/lib/touch";

import { Composer } from "./Composer";
import { TopBar } from "./layout";
import { useStartConversation } from "./startConversation";

/** Trois façons de commencer sans rien écrire : ce sont de vrais messages, envoyés tels quels. */
const STARTS = ["Organise ma journée", "Aide-moi à commencer", "Qu'est-ce qui presse ?"];

/**
 * Discuter (D-AC) : une nouvelle conversation, prête à écrire ou à parler, trois phrases prêtes juste
 * au-dessus du champ, et les conversations d'avant à un appui. Tout est en bas, près du pouce. Au doigt,
 * le clavier attend qu'on touche le champ : ouvert d'office, il cacherait la barre du bas.
 */
export function NewConversationScreen() {
  const { start, busy, error } = useStartConversation();
  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <TopBar />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex min-h-full max-w-3xl flex-col justify-end gap-2.5 px-4 pt-4 pb-36 sm:px-6 lg:justify-center">
          <div className="mb-2.5 flex items-center justify-between gap-3">
            <h1 className="text-2xl font-bold">Je t'écoute</h1>
            <Link to="/discussions" className={buttonVariants({ variant: "secondary", size: "sm", className: "lg:hidden" })}>
              <History aria-hidden="true" />
              Conversations
            </Link>
          </div>
          {STARTS.map((text) => (
            <button
              key={text}
              type="button"
              disabled={busy}
              className="min-h-13 rounded-full bg-soft px-5 text-left transition-[background-color,scale] hover:bg-hover active:scale-[0.98] disabled:opacity-40"
              onClick={() => void start(text)}
            >
              {text}
            </button>
          ))}
          {error && (
            <p role="alert" className="px-4 text-danger">
              La conversation n'a pas pu être créée. Vérifie ta connexion, puis réessaie.
            </p>
          )}
        </div>
      </div>
      <Composer
        onSend={(text) => void start(text)}
        disabled={busy}
        autoFocus={!touchScreen()}
        aboveBar
        footer={<p className="mt-2 text-center text-xs text-ink-muted">Lorakus peut se tromper : vérifie ce qui compte.</p>}
      />
    </div>
  );
}
