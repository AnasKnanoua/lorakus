import { queryOptions } from "@tanstack/react-query";

import { listAssessments, listCourses } from "@/api/academic";
import { listIdeas, listProjects } from "@/api/projects";
import { listUpcoming } from "@/api/reminders";
import { getAccountSettings, getChatAI } from "@/api/account";
import { listModules } from "@/api/modules";
import { getNext, getToday } from "@/api/planning";
import { getPushInfo, getReminder, listReminders } from "@/api/notifications";
import { listPreparations, type Preparation } from "@/api/preparations";
import { getRevision } from "@/api/revision";
import { getTelegram } from "@/api/telegram";
import { listWaiting } from "@/api/tools";
import { getConversation, listConversations } from "@/api/assistant";
import { listSubscriptions } from "@/api/calendars";
import { fetchMe } from "@/api/auth";
import { getProposalsEnabled, listFacts, searchFacts } from "@/api/memory";

import { shouldRetry } from "./queryClient";

export const meQuery = queryOptions({
  queryKey: ["me"],
  queryFn: fetchMe,
  staleTime: 5 * 60_000,
  // Lue avant d'afficher quoi que ce soit : hors ligne, échouer tout de suite au lieu d'attendre le réseau.
  networkMode: "always",
  retry: (failures, error) => navigator.onLine && shouldRetry(failures, error),
});

export const conversationsQuery = queryOptions({
  queryKey: ["assistant", "conversations"],
  queryFn: listConversations,
});

export const conversationQuery = (id: string) =>
  queryOptions({
    queryKey: ["assistant", "conversation", id],
    queryFn: () => getConversation(id),
  });

/** Faits de la memoire ; relus regulierement pour signaler les propositions en attente. */
export const factsQuery = queryOptions({
  queryKey: ["memory", "facts"],
  queryFn: listFacts,
  staleTime: 30_000,
  refetchInterval: 120_000,
});

export const memorySettingsQuery = queryOptions({
  queryKey: ["memory", "settings"],
  queryFn: getProposalsEnabled,
});

/** Recherche par le sens dans la memoire (PR 37b) ; question deja stabilisee par l'appelant. */
export const memorySearchQuery = (q: string) =>
  queryOptions({
    queryKey: ["memory", "search", q],
    queryFn: () => searchFacts(q),
    staleTime: 30_000,
  });

/** Modules et leur etat (PR 59) : le bandeau des modules indispensables les relit au retour
 * sur l'onglet, pour voir un module desactive ailleurs (chat, autre appareil). */
export const modulesQuery = queryOptions({
  queryKey: ["modules"],
  queryFn: listModules,
  staleTime: 60_000,
});

export const accountSettingsQuery = queryOptions({
  queryKey: ["account", "settings"],
  queryFn: getAccountSettings,
  staleTime: 5 * 60_000,
});

/** L'état de « Mon Claude » change avec les messages : relu à chaque ouverture des réglages. */
export const chatAIQuery = queryOptions({
  queryKey: ["account", "chat-ai"],
  queryFn: getChatAI,
});

/** Abonnements aux calendriers (PR 45) : relus souvent tant qu'une synchronisation attend. */
export const subscriptionsQuery = queryOptions({
  queryKey: ["calendars", "subscriptions"],
  queryFn: listSubscriptions,
  refetchInterval: (query) => (query.state.data?.some((s) => s.status === "pending") ? 5_000 : 60_000),
});

/** Cours (PR 46). */
export const coursesQuery = queryOptions({
  queryKey: ["academic", "courses"],
  queryFn: listCourses,
});

/** Evaluations ouvertes ou terminees (PR 46) ; relues chaque minute : une tache terminee dans
 * le chat termine son evaluation quelques secondes plus tard, par un evenement. */
export const assessmentsQuery = (state: "open" | "done") =>
  queryOptions({
    queryKey: ["academic", "assessments", state],
    queryFn: () => listAssessments(state),
    refetchInterval: 60_000,
  });

/** Ma journee (PR 47) ; relue chaque minute : le plan part de « maintenant ». */
export const todayQuery = queryOptions({
  queryKey: ["planning", "today"],
  queryFn: getToday,
  refetchInterval: 60_000,
});

/** « Quoi faire ? » (PR 65b) : jamais gardée après la page, et relue au retour sur l'application
 * (« demain » devient « aujourd'hui »). L'écran, lui, garde la tâche déjà affichée. */
export const nextQuery = queryOptions({
  queryKey: ["planning", "next"],
  queryFn: getNext,
  gcTime: 0,
  refetchOnWindowFocus: true,
});

/** Projets (PR 51) : actifs (le moins avancé d'abord) ou terminés ; relus chaque minute : une
 * tâche terminée dans le chat termine sa tâche de projet quelques secondes plus tard. */
export const projectsQuery = (state: "active" | "done") =>
  queryOptions({
    queryKey: ["projects", "projects", state],
    queryFn: () => listProjects(state),
    refetchInterval: 60_000,
  });

/** Boîte d'idées (PR 51) : dans la boîte, ou archivées. */
export const ideasQuery = (state: "inbox" | "archived") =>
  queryOptions({
    queryKey: ["projects", "ideas", state],
    queryFn: () => listIdeas(state),
  });

/** Rappels de Ma journée (P5) ; relus chaque minute : le serveur en décide. */
export const remindersQuery = queryOptions({
  queryKey: ["notifications", "cards"],
  queryFn: listReminders,
  refetchInterval: 60_000,
});

/** Ce qu'il a dicté et pas encore confirmé (D-AR), en tête de Ma journée. */
export const waitingQuery = queryOptions({
  queryKey: ["tools", "confirmations"],
  queryFn: listWaiting,
  refetchInterval: 60_000,
});

/** Page « Rappels » : à venir et réguliers ; relus chaque minute : l'un d'eux vient peut-être de partir. */
export const upcomingQuery = queryOptions({
  queryKey: ["reminders"],
  queryFn: listUpcoming,
  refetchInterval: 60_000,
});

/** Le rappel d'une notification (PR 65a) : une seule lecture, la page ne reste pas ouverte. */
export const reminderQuery = (id: string) =>
  queryOptions({
    queryKey: ["notifications", "card", id],
    queryFn: () => getReminder(id),
  });

/** Notifications : clé publique du serveur et appareils abonnés (P5). */
export const pushQuery = queryOptions({
  queryKey: ["notifications", "push"],
  queryFn: getPushInfo,
});

/** Préparations à lire (P5) : le briefing du lendemain. Relues chaque minute. */
export const preparationsQuery = queryOptions({
  queryKey: ["preparations"],
  queryFn: listPreparations,
  refetchInterval: 60_000,
});

/** Les résumés du matin à lire (Mes choses), un par jour. */
export const morningQuery = queryOptions({
  ...preparationsQuery,
  select: (all: Preparation[]) => all.filter((p) => p.kind === "briefing"),
});

/** Bot Telegram (P5) : configuré sur le serveur, compte lié, rappels choisis. */
export const telegramQuery = queryOptions({
  queryKey: ["telegram"],
  queryFn: getTelegram,
});

/** Rappel quotidien de révision ; relu chaque minute (« faite » redevient faux à minuit). */
export const revisionQuery = queryOptions({
  queryKey: ["revision"],
  queryFn: getRevision,
  refetchInterval: 60_000,
});
