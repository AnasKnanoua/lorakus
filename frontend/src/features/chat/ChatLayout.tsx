import { useQuery } from "@tanstack/react-query";
import { Outlet } from "@tanstack/react-router";
import { useCallback, useMemo, useState } from "react";

import { AssistantDisabledError } from "@/api/assistant";
import { Notice, NoticeProvider, useNoticeHost } from "@/components/Notice";
import { Orb } from "@/components/Orb";
import { TimezoneBanner } from "@/features/account/TimezoneBanner";
import { CaptureButton } from "@/features/capture/CaptureButton";
import { EssentialModulesBanner } from "@/features/modules/EssentialModulesBanner";
import { cn } from "@/lib/cn";
import { conversationsQuery } from "@/lib/queries";

import { EnableAssistant } from "./EnableAssistant";
import { LayoutContext } from "./layout";
import { PlacesBar } from "./PlacesBar";
import { Sidebar } from "./Sidebar";

const COLLAPSED_KEY = "lorakus.sidebar.collapsed";

/** Preference d'affichage seulement (aucune donnee personnelle) ; stockage facultatif. */
function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * Mise en page : la barre a quatre mots en bas sur telephone (PlacesBar), la barre laterale
 * repliable sur ordinateur.
 * La zone principale n'affiche rien tant qu'on ne sait pas si l'assistant est active : sinon
 * l'accueil s'affichait un instant avant l'ecran d'activation.
 */
export function ChatLayout() {
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const conversations = useQuery(conversationsQuery);
  const disabled = conversations.error instanceof AssistantDisabledError;
  const setSidebar = useCallback((value: boolean) => {
    setCollapsed(value);
    try {
      window.localStorage.setItem(COLLAPSED_KEY, value ? "1" : "0");
    } catch {
      // Stockage indisponible : la preference vaut pour cette session seulement.
    }
  }, []);

  const notice = useNoticeHost();
  const [captureOpen, setCaptureOpen] = useState(false);
  const layout = useMemo(
    () => ({
      sidebarCollapsed: collapsed,
      expandSidebar: () => {
        setSidebar(false);
      },
      openCapture: () => {
        setCaptureOpen(true);
      },
    }),
    [collapsed, setSidebar],
  );

  return (
    <LayoutContext.Provider value={layout}>
      <NoticeProvider value={notice.say}>
      <div className="flex h-dvh flex-col overflow-hidden bg-background pt-[env(safe-area-inset-top)] pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)] lg:flex-row">
        <aside
          aria-hidden={collapsed}
          inert={collapsed}
          className={cn(
            "vt-sidebar relative z-20 hidden shrink-0 lg:block",
            collapsed ? "w-0" : "w-[280px]",
          )}
        >
          {/* La page prend sa place d'un coup ; seule la barre glisse, sans recalculer la mise en page. */}
          <div
            className={cn(
              "h-full w-[280px] transition-transform motion-reduce:transition-none",
              collapsed ? "-translate-x-full duration-(--time-out)" : "duration-(--time-in)",
            )}
          >
            <Sidebar
              onCollapse={() => {
                setSidebar(true);
              }}
            />
          </div>
        </aside>

        <main className="vt-page relative flex min-h-0 min-w-0 flex-1 flex-col">
          {conversations.isPending ? (
            <div className="flex flex-1 items-center justify-center" aria-busy="true">
              <Orb thinking className="size-8" />
              <span className="sr-only">Chargement…</span>
            </div>
          ) : (
            <>
              {/* Au-dessus de tout, ecran d'activation de l'assistant compris (PR 59). */}
              <EssentialModulesBanner />
              {/* Noter une idée depuis n'importe quelle page, assistant désactivé compris (PR 62). */}
              <CaptureButton open={captureOpen} onOpenChange={setCaptureOpen} />
              {disabled ? (
                <EnableAssistant />
              ) : (
                <>
                  <TimezoneBanner />
                  <Outlet />
                </>
              )}
            </>
          )}
          {/* Après la page : on y arrive au clavier en la quittant par le bas. */}
          <Notice host={notice} />
        </main>
        <PlacesBar />
      </div>
      </NoticeProvider>
    </LayoutContext.Provider>
  );
}
