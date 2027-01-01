import type { QueryClient } from "@tanstack/react-query";
import {
  type RouterHistory,
  Outlet,
  createRootRouteWithContext,
  createRoute,
  createRouter,
  lazyRouteComponent,
  redirect,
  useParams,
} from "@tanstack/react-router";

import { AcademicScreen } from "@/features/academic/AcademicScreen";
import { MissedShareScreen, StoppedScreen, UnreachableError } from "@/features/capture/ShareScreens";
import { NowScreen } from "@/features/now/NowScreen";
import { IdeasScreen } from "@/features/projects/IdeasScreen";
import { ProjectScreen } from "@/features/projects/ProjectScreen";
import { ProjectsScreen } from "@/features/projects/ProjectsScreen";
import { RemindersScreen } from "@/features/reminders/RemindersScreen";
import { TodayScreen } from "@/features/today/TodayScreen";
import { LoginScreen } from "@/features/auth/LoginScreen";
import { ChatLayout } from "@/features/chat/ChatLayout";
import { ConversationScreen } from "@/features/chat/ConversationScreen";
import { ConversationsScreen } from "@/features/chat/ConversationsScreen";
import { NewConversationScreen } from "@/features/chat/NewConversationScreen";
import { CalendarsScreen } from "@/features/calendars/CalendarsScreen";
import { DataScreen } from "@/features/data/DataScreen";
import { MemoryScreen } from "@/features/memory/MemoryScreen";
import { MorningScreen } from "@/features/things/MorningScreen";
import { SettingsScreen } from "@/features/things/SettingsScreen";
import { ThingsScreen } from "@/features/things/ThingsScreen";
import { meQuery } from "@/lib/queries";
import { moveBetween } from "@/navigation";

interface RouterContext {
  queryClient: QueryClient;
}

/**
 * Qui est connecté. Sans réponse du serveur, ce qu'on savait déjà vaut encore : changer de page dans
 * le métro ne doit pas remplacer l'application, ni perdre ce qui est écrit. L'API garde le dernier mot.
 */
async function session(queryClient: QueryClient) {
  try {
    return await queryClient.query(meQuery);
  } catch (cause) {
    const known = queryClient.getQueryData(meQuery.queryKey);
    if (known === undefined) throw new UnreachableError("serveur injoignable", { cause });
    return known;
  }
}

const rootRoute = createRootRouteWithContext<RouterContext>()({
  component: Outlet,
  // Serveur injoignable à l'ouverture, ou page en panne : le partage en attente y est montré (D-AL).
  errorComponent: StoppedScreen,
});

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/connexion",
  beforeLoad: async ({ context }) => {
    if (await session(context.queryClient)) {
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- API du routeur
      throw redirect({ to: "/" });
    }
  },
  component: LoginScreen,
});

// Toutes les pages de l'application exigent une session.
const appRoute = createRoute({
  getParentRoute: () => rootRoute,
  id: "app",
  beforeLoad: async ({ context }) => {
    if (!(await session(context.queryClient))) {
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- API du routeur
      throw redirect({ to: "/connexion" });
    }
  },
  component: ChatLayout,
});

// L'accueil : Mes choses (D-AC).
const homeRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/",
  component: ThingsScreen,
});

// Rappels a venir, depuis Mes choses.
const remindersRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/rappels",
  component: RemindersScreen,
});

// Resume du matin : ouvert depuis Mes choses, seulement s'il y en a un a lire.
const morningRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/resume",
  component: MorningScreen,
});

const settingsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/reglages",
  component: SettingsScreen,
});

// Discuter s'ouvre sur /nouvelle ; celles d'avant ont leur page.
const conversationsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/discussions",
  component: ConversationsScreen,
});

const newConversationRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/nouvelle",
  component: NewConversationScreen,
});

function ConversationRoute() {
  const { conversationId } = useParams({ from: "/app/c/$conversationId" });
  // Un ecran neuf par conversation : rien du tour en direct precedent ne la suit.
  return <ConversationScreen key={conversationId} />;
}

const conversationRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/c/$conversationId",
  component: ConversationRoute,
});

const memoryRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/memoire",
  component: MemoryScreen,
});

// Mes donnees (PR 41) : export et suppression, depuis Reglages.
const dataRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/donnees",
  component: DataScreen,
});

// Notifications (P5) : appareils abonnés et règles, depuis Réglages.
// Chargée à la demande : une page de réglages rarement ouverte n'alourdit pas le premier chargement.
const notificationsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/notifications",
  component: lazyRouteComponent(() => import("@/features/notifications/NotificationsScreen"), "NotificationsScreen"),
});

// Révisions : cible du rappel quotidien, aussi depuis Mes choses. Chargée à la demande.
const revisionRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/revisions",
  component: lazyRouteComponent(() => import("@/features/revision/RevisionScreen"), "RevisionScreen"),
});

// Calendriers (PR 45) : abonnements ICS, depuis Mes choses.
const calendarsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/calendriers",
  component: CalendarsScreen,
});

// Projets, un projet et ses etapes, et les idees (PR 51, D-AC) : du module projects.
const projectsRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/projets",
  component: ProjectsScreen,
});

const projectRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/projets/$projectId",
  component: ProjectRouteScreen,
});

function ProjectRouteScreen() {
  const { projectId } = useParams({ from: "/app/projets/$projectId" });
  return <ProjectScreen key={projectId} projectId={projectId} />;
}

const ideasRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/idees",
  component: IdeasScreen,
});

// Cours (PR 46) : devoirs et examens du module academic.
const academicRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/academic",
  component: AcademicScreen,
});

/** Le rappel touché, dans l'adresse d'une notification (« /today?signal=<id> », dispatch.py). */
function signalSearch(search: Record<string, unknown>): { signal?: string } {
  return typeof search.signal === "string" && search.signal !== "" ? { signal: search.signal } : {};
}

// Ma journee (PR 47) : agenda du jour, plan propose, retards, echeances. Une notification
// vise cette page avec son rappel : elle ouvre « Commence maintenant » (PR 65a), y compris
// celles deja recues.
const todayRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/today",
  validateSearch: signalSearch,
  beforeLoad: ({ search }) => {
    if (search.signal !== undefined) {
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- API du routeur
      throw redirect({ to: "/maintenant", search: { signal: search.signal }, replace: true });
    }
  },
  component: TodayScreen,
});

// Commence maintenant (PR 65a) : une seule chose, celle de la notification touchee ; sans
// rappel, « Quoi faire ? » (PR 65b). Chargee avec l'application : c'est la page qu'on attend le moins longtemps.
const nowRoute = createRoute({
  getParentRoute: () => appRoute,
  path: "/maintenant",
  validateSearch: signalSearch,
  component: NowScreen,
});

// Un partage que le service worker n'a pas reçu (D-AL). Sans session : effacer les données du
// navigateur enlève à la fois le service worker et la session.
const missedShareRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/partage",
  component: MissedShareScreen,
});

const routeTree = rootRoute.addChildren([
  loginRoute,
  missedShareRoute,
  appRoute.addChildren([homeRoute, remindersRoute, morningRoute, settingsRoute, conversationsRoute, newConversationRoute, conversationRoute, memoryRoute, dataRoute, notificationsRoute, revisionRoute, calendarsRoute, academicRoute, projectsRoute, projectRoute, ideasRoute, todayRoute, nowRoute]),
]);

/** history : barre d'adresse du navigateur par defaut ; historique en memoire dans les tests. */
export function makeRouter(queryClient: QueryClient, history?: RouterHistory) {
  return createRouter({
    routeTree,
    context: { queryClient },
    defaultPreload: false,
    // Sans la prise en charge des types par le navigateur, la page change sans mouvement (styles.css).
    defaultViewTransition: {
      types: ({ fromLocation, toLocation }) => {
        if (!fromLocation) return false;
        const undo = toLocation.state.__TSR_index < fromLocation.state.__TSR_index;
        const move = moveBetween(fromLocation.pathname, toLocation.pathname, undo);
        return move === null ? false : [move];
      },
    },
    ...(history ? { history } : {}),
  });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof makeRouter>;
  }
}
