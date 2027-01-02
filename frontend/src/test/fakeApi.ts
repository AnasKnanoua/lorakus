/**
 * Faux backend pour les tests d'ecrans : memes routes, codes et formats que l'API reelle
 * (verifies par ses propres tests, cote backend). Remplace globalThis.fetch.
 */
import { vi } from "vitest";

import type { Schemas } from "@/api/client";

export interface FakeMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "ok" | "interrupted" | "fallback";
  model: string | null;
  cost_usd: string | null;
  created_at: string;
  actions?: FakeAction[];
}

/** Outil d'une reponse (PR 38), au format de l'API (ActionOut). */
export interface FakeAction {
  kind: "activity" | "card";
  tool: string;
  label?: string;
  ok?: boolean;
  confirmation_id?: string;
  risk?: "write" | "sensitive";
  summary?: string;
  /** Le changement peut etre valide avec d'autres, en une liste (PR 64c). */
  groupable?: boolean;
  expires_at?: string;
  status?: "pending" | "confirmed" | "cancelled" | "expired" | "replaced";
}

export interface FakeFact {
  id: string;
  content: string;
  category: "identity" | "preference" | "project" | "habit" | "studies" | "other";
  status: "proposed" | "verified";
  source_kind: "manual" | "conversation";
  evidence: string | null;
  from_conversation: string | null;
  created_at: string;
  confirmed_at: string | null;
}

export interface FakeState {
  /** Prévenir au début de chaque tâche prévue ; `Fail` : l'enregistrer échoue. */
  plannedStarts: boolean;
  freeTimeInvites: boolean;
  /** Qui répond dans le chat (ADR 0047). Par défaut : pas encore de passerelle. */
  chatAI: Schemas["ChatAIOut"];
  chatAIFail: boolean;
  plannedStartsFail: boolean;
  loggedIn: boolean;
  password: string;
  secondFactor: string | null;
  /** Production : la double authentification doit etre activee avant toute connexion. */
  secondFactorSetupRequired: boolean;
  assistantEnabled: boolean;
  conversations: Map<string, { id: string; title: string; messages: FakeMessage[] }>;
  /** Reponse que le prochain message recevra, decoupee en morceaux de flux. */
  nextReply: {
    chunks: string[];
    status: "ok" | "interrupted" | "fallback";
    budgetWarning?: boolean;
    /** Outils et cartes envoyes apres le texte, comme les evenements tool et card du serveur. */
    actions?: FakeAction[];
  };
  /** Simule une coupure reseau a l'envoi du prochain message. */
  failNextSend: boolean;
  /** La prochaine creation de conversation echoue comme une coupure reseau. */
  failNextCreate: boolean;
  /** Si defini, le flux s'arrete apres les morceaux de texte jusqu'a ce que la promesse aboutisse. */
  holdReply: Promise<void> | null;
  requests: { method: string; path: string; body: unknown }[];
  facts: FakeFact[];
  /** Recherche par le sens (PR 37b) : question -> identifiants des faits renvoyes, dans l'ordre. */
  semantic: Record<string, string[]>;
  proposalsEnabled: boolean;
  /** Derniere preuve d'identite trop ancienne : « tout oublier » repond 403. */
  reauthStale: boolean;
  /** Cartes de confirmation, par identifiant (PR 38). */
  cards: Map<string, FakeAction>;
  /** Ce qui attend encore sa confirmation (D-AR) : ce que rend GET /tools/confirmations. */
  waiting: Schemas["WaitingOut"];
  waitingFails: boolean;
  /** Cartes que le serveur ne peut pas executer : identifiant -> raison (PR 64c). */
  failingCards: Map<string, string>;
  /** Explications des reponses (PR 39), par identifiant de message ; absente : 404. */
  traces: Map<string, unknown>;
  /** Exports telecharges (PR 41) : contenu renvoye par GET /api/v1/data/export. */
  exportBody: unknown;
  /** Fuseau du compte (PR 44) ; par defaut celui de l'appareil de test (aucun bandeau). */
  timezone: string;
  /** Module calendars (PR 45) et ses abonnements ; l'adresse n'est jamais renvoyee. */
  calendarsEnabled: boolean;
  subscriptions: FakeSubscription[];
  /** Module academic (PR 46) : cours, evaluations, et le jour qu'il est « chez l'utilisateur ». */
  academicEnabled: boolean;
  courses: FakeCourse[];
  assessments: FakeAssessment[];
  academicToday: string;
  /** Ma journee (PR 47) : ce que rend GET /planning/today, tel quel ; null : refus definitif (403, sans nouvel essai). */
  today: FakeToday | null;
  /** « Quoi faire ? » (PR 65b) : ce que rend GET /planning/next ; null : panne du reseau. */
  next: FakeNextTask[] | null;
  /** Jours dont le cadre a ete efface par DELETE /planning/days/{day} (PR 49). */
  clearedDays: string[];
  /** Ce que POST /planning/tasks/{id}/reopen remet en place, par tache terminee (D-AH). */
  finished: Map<string, () => void>;
  /** Module projects (PR 51) : idees et projets (taches comprises), tels que l'API les rend. */
  projectsEnabled: boolean;
  /** Module revision : désactivé (404) par défaut, comme pour un compte existant. */
  revisionEnabled: boolean;
  revision: FakeRevision;
  ideas: FakeIdea[];
  /** Textes recus par POST /api/v1/capture, dans l'ordre (PR 62). */
  captures: string[];
  /** Dictee (PR 63) : disponible ou non, et ce que rend chaque transcription, dans l'ordre
   * (un texte : 200 ; { status, detail } : refus). Enregistrements recus : type et taille. */
  speechAvailable: boolean;
  speechMaxSeconds: number;
  transcripts: (string | { status: number; detail: string })[];
  dictations: { type: string; size: number }[];
  projects: FakeProject[];
  /** Page « Rappels » : à venir, réguliers et avertissement ; null : panne du réseau. Un moment avant
   * `remindersNow` (AAAA-MM-JJTHH:MM, heure du compte) est refusé. */
  upcoming: Schemas["RemindersOut"] | null;
  remindersNow: string;
  /** Rappels de Ma journée (P5) : ce que rend GET /notifications/cards ; une réponse les retire
   * (close) ou les cache (later). Explications par identifiant ; absente : 404. */
  reminders: FakeReminder[];
  reminderWhy: Map<string, FakeReminderWhy>;
  /** Rappels ouverts depuis une notification (PR 65a) : ce que rend GET /notifications/cards/{id}
   * (absent : 404) ; `later` : ce que rend « Plus tard », selon l'heure demandée. */
  reminderDetails: Map<string, FakeReminderDetail>;
  /** Rappels repoussés : cachés de la liste, mais on peut encore changer leur heure. */
  postponed: string[];
  later: (hour: string | null) => FakeComeback | null; // null : refus, le rappel s'arrête avant
  /** Notifications (P5) : clé publique (null : indisponible) et appareils abonnés. */
  pushKey: string | null;
  devices: FakeDevice[];
  /** Préparations à lire (P5) : une lecture (consulted) les retire. */
  preparations: FakePreparation[];
  /** Bot Telegram (P5) : configuré, lié, rappels choisis ; `telegramLinkOnCode` : le compte
   * se lie dès qu'un code est demandé (le bot l'aurait reçu). */
  telegram: FakeTelegram;
  telegramLinkOnCode: boolean;
  /** Module focus (le Sergent, PR 59) : indispensable ; GET /modules le dit desactive, et
   * PUT /modules/focus repond focusEnableStatus (200 : active). */
  focusEnabled: boolean;
  focusEnableStatus: number;
}

export type FakeNextTask = Schemas["NextTaskOut"];
export type FakeReminder = Schemas["ReminderOut"];
export type FakeReminderDetail = Schemas["ReminderDetailOut"];
export type FakeComeback = Schemas["LaterOut"];
export type FakeReminderWhy = Schemas["ReminderWhyOut"];
export type FakeDevice = Schemas["PushDeviceOut"];
export type FakePreparation = Schemas["PreparationOut"];
export type FakeTelegram = Schemas["TelegramOut"];

export type FakeIdea = Schemas["IdeaOut"];
export type FakeProject = Schemas["ProjectOut"];

export type FakeRevision = Schemas["RevisionSettingsOut"];

export type FakeToday = Schemas["TodayOut"];

export function emptyToday(overrides: Partial<FakeToday> = {}): FakeToday {
  return {
    day: "2026-11-18",
    timezone: "Europe/Istanbul",
    generated_at: "2026-11-18T04:30:00Z",
    frame: null,
    note: "Aucune tâche à faire : rien à proposer.",
    warning: null,
    agenda: [],
    plan: [],
    planned_minutes: 0,
    tomorrow: null,
    unplanned: [],
    unestimated: [],
    overdue: [],
    upcoming: [],
    ...overrides,
  };
}

export interface FakeCourse {
  id: string;
  name: string;
}

export interface FakeAssessment {
  id: string;
  course_id: string | null;
  kind: "assignment" | "exam";
  title: string;
  due_on: string | null;
  weight: number | null;
  estimate_minutes: number | null;
  status: "open" | "done";
  completed_at: string | null;
  /** Temps passe envoye a la fin (PR 49) ; absent tant que l'evaluation est ouverte. */
  actual_minutes?: number | null;
  /** Seances de revision d'un examen (D-AQ) ; absent : aucune. */
  sessions?: Schemas["SessionsOut"] | null;
}

export interface FakeSubscription {
  id: string;
  name: string;
  hint: string;
  status: "pending" | "ok" | "error";
  error: string | null;
  entries_count: number;
  skipped_count: number;
  truncated: boolean;
  last_attempt_at: string | null;
  last_success_at: string | null;
  next_sync_at: string;
  created_at: string;
}

const NOW = "2026-11-12T12:00:00Z";

function json(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function sse(
  deltas: { event: string; data: unknown }[],
  done: { event: string; data: unknown },
  hold: Promise<void> | null,
  onDone: () => void,
): Response {
  const encoder = new TextEncoder();
  const send = (controller: ReadableStreamDefaultController<Uint8Array>, e: { event: string; data: unknown }) => {
    // Chaque evenement dans son propre morceau, comme sur le reseau.
    controller.enqueue(encoder.encode(`event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`));
  };
  const body = new ReadableStream<Uint8Array>({
    async start(controller) {
      for (const e of deltas) send(controller, e);
      if (hold) await hold;
      onDone(); // comme le serveur : la reponse n'est enregistree qu'a la fin du flux
      send(controller, done);
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

const SERGENT_ESSENTIAL =
  "Sans le Sergent, Lorakus ne surveille pas tes échéances : aucun rappel, aucun briefing.";

/** GET /api/v1/modules, au format de l'API (ModuleResponse). */
function fakeModules(state: FakeState): Schemas["ModuleResponse"][] {
  const module = (id: string, name: string, enabled: boolean, essential: string | null = null) => ({
    id,
    name,
    version: "0.1.0",
    description: name,
    enabled,
    config: {},
    config_schema: null,
    permissions: [],
    depends_on: [],
    frontend: null,
    essential,
  });
  return [
    module("academic", "Cours", state.academicEnabled),
    module("assistant", "Assistant", state.assistantEnabled),
    module("calendars", "Calendriers", state.calendarsEnabled),
    module("focus", "Sergent", state.focusEnabled, SERGENT_ESSENTIAL),
    module("projects", "Projets", state.projectsEnabled),
    module("revision", "Révisions", state.revisionEnabled),
  ];
}

/** Outils sensibles confirmes par la carte seule (backend : ToolSpec.proof_exempt, PR 62). */
const PROOF_EXEMPT = new Set(["assistant.forget_memory", "assistant.delete_task"]);

export function installFakeApi(overrides: Partial<FakeState> = {}): FakeState {
  const state: FakeState = {
    loggedIn: false,
    password: "un mot de passe assez long",
    secondFactor: null,
    secondFactorSetupRequired: false,
    assistantEnabled: true,
    conversations: new Map(),
    nextReply: { chunks: ["Bonjour", " Anas."], status: "ok" },
    failNextSend: false,
    failNextCreate: false,
    holdReply: null,
    requests: [],
    facts: [],
    semantic: {},
    proposalsEnabled: true,
    reauthStale: false,
    cards: new Map(),
    waiting: { lines: [], more: 0 },
    waitingFails: false,
    failingCards: new Map(),
    traces: new Map(),
    exportBody: { format: 1, account: { email: "anas@example.com" } },
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    plannedStarts: true,
    freeTimeInvites: true,
    chatAI: {
      choice: "my_claude",
      answering: "api_key",
      my_claude: "absent",
      limited_until: null,
      api_key: "ready",
    },
    chatAIFail: false,
    plannedStartsFail: false,
    calendarsEnabled: true,
    subscriptions: [],
    academicEnabled: true,
    courses: [],
    assessments: [],
    academicToday: "2026-11-18",
    today: emptyToday(),
    next: [],
    clearedDays: [],
    finished: new Map(),
    projectsEnabled: true,
    revisionEnabled: false,
    revision: { enabled: false, remind_at: "18:00", days: [1, 2, 3, 4, 5, 6, 7], url: null, done_today: false, next_at: null },
    ideas: [],
    captures: [],
    speechAvailable: true,
    speechMaxSeconds: 120,
    transcripts: [],
    dictations: [],
    projects: [],
    upcoming: { upcoming: [], recurring: [], notice: null },
    remindersNow: "2026-11-18T14:20",
    reminders: [],
    focusEnabled: true,
    focusEnableStatus: 200,
    reminderWhy: new Map(),
    postponed: [],
    reminderDetails: new Map(),
    later: () => ({ returns_at: null, why: null, notify_at: null }),
    pushKey: null,
    devices: [],
    preparations: [],
    telegram: { available: false, linked: false, notify: false, linked_at: null, last_message_at: null },
    telegramLinkOnCode: false,
    ...overrides,
  };
  let counter = 0;
  const nextId = () => `00000000-0000-4000-8000-${String(++counter).padStart(12, "0")}`;

  const handler = async (input: RequestInfo | URL): Promise<Response> => {
    const request = input instanceof Request ? input : new Request(input);
    const url = new URL(request.url, "http://localhost");
    // Dictee (PR 63) : le corps est de l'audio brut, jamais du JSON.
    if (url.pathname === "/api/v1/speech/transcriptions" && request.method === "POST") {
      const audio = await request.blob();
      state.dictations.push({ type: request.headers.get("content-type") ?? "", size: audio.size });
      state.requests.push({ method: "POST", path: url.pathname, body: undefined });
      const next = state.transcripts.shift() ?? "Texte dicté";
      return typeof next === "string" ? json(200, { text: next }) : json(next.status, { detail: next.detail });
    }
    const text = request.method === "GET" || request.method === "DELETE" ? "" : await request.text();
    const body: unknown = text ? JSON.parse(text) : undefined;
    state.requests.push({ method: request.method, path: url.pathname, body });
    const path = url.pathname;

    if (path === "/api/v1/auth/login" && request.method === "POST") {
      const b = body as { password: string; second_factor?: string };
      if (b.password !== state.password) {
        return json(401, { detail: "Identifiants invalides." });
      }
      if (state.secondFactorSetupRequired) {
        return json(403, { detail: { code: "second_factor_setup_required", message: "A activer." } });
      }
      if (state.secondFactor && b.second_factor !== state.secondFactor) {
        return json(401, { detail: { code: "second_factor_required", message: "Code requis." } });
      }
      state.loggedIn = true;
      return new Response(null, { status: 204 });
    }
    if (!state.loggedIn) {
      return json(401, { detail: "Session absente ou expiree." });
    }
    const account = () => ({
      timezone: state.timezone,
      default_timezone: "Europe/Paris",
      planned_starts: state.plannedStarts,
      free_time_invites: state.freeTimeInvites,
    });
    if (path === "/api/v1/account/chat-ai") {
      if (request.method === "PUT") {
        if (state.chatAIFail) return json(503, { detail: "Indisponible." });
        const { choice } = body as { choice: "my_claude" | "api_key" };
        const works = ["connected", "untried"].includes(state.chatAI.my_claude);
        const key = state.chatAI.api_key === "ready" ? ("api_key" as const) : null;
        state.chatAI = { ...state.chatAI, choice, answering: choice === "my_claude" && works ? "my_claude" : key };
      }
      return json(200, state.chatAI);
    }
    if (path === "/api/v1/account/free-time-invites" && request.method === "PUT") {
      state.freeTimeInvites = (body as { enabled: boolean }).enabled;
      return json(200, account());
    }
    if (path === "/api/v1/account/planned-starts" && request.method === "PUT") {
      if (state.plannedStartsFail) return json(503, { detail: "Indisponible." });
      state.plannedStarts = (body as { enabled: boolean }).enabled;
      return json(200, account());
    }
    if (path === "/api/v1/account/settings" && request.method === "GET") {
      return json(200, account());
    }
    if (path === "/api/v1/account/timezone" && request.method === "PUT") {
      state.timezone = (body as { timezone: string }).timezone;
      return json(200, account());
    }
    if (path === "/api/v1/auth/me") {
      return json(200, { id: "u1", email: "anas@example.com", role: "owner", totp_enabled: false });
    }
    if (path === "/api/v1/auth/logout") {
      state.loggedIn = false;
      return new Response(null, { status: 204 });
    }
    if (path === "/api/v1/modules" && request.method === "GET") {
      return json(200, fakeModules(state));
    }
    if (path === "/api/v1/modules/focus" && request.method === "PUT") {
      if (state.focusEnableStatus !== 200) {
        return json(state.focusEnableStatus, { detail: "Refusé." });
      }
      state.focusEnabled = (body as { enabled: boolean }).enabled;
      return json(200, fakeModules(state).find((m) => m.id === "focus"));
    }
    if (path === "/api/v1/modules/assistant" && request.method === "PUT") {
      state.assistantEnabled = true;
      return json(200, { id: "assistant", enabled: true, config: {} });
    }
    if (path.startsWith("/api/v1/assistant/") && !state.assistantEnabled) {
      return json(404, { detail: "Module indisponible." });
    }
    if (path === "/api/v1/assistant/conversations" && request.method === "GET") {
      return json(
        200,
        [...state.conversations.values()].reverse().map((c) => ({
          id: c.id,
          title: c.title,
          created_at: NOW,
          updated_at: NOW,
        })),
      );
    }
    if (path === "/api/v1/assistant/conversations" && request.method === "POST") {
      if (state.failNextCreate) {
        state.failNextCreate = false;
        throw new TypeError("Failed to fetch");
      }
      const id = nextId();
      state.conversations.set(id, { id, title: "Nouvelle conversation", messages: [] });
      return json(201, { id, title: "Nouvelle conversation", created_at: NOW, updated_at: NOW });
    }
    // Toutes les conversations (PR 41) : avant la route generale /conversations/{id}.
    if (path === "/api/v1/assistant/conversations" && request.method === "DELETE") {
      // Sans preuve d'identite depuis la PR 62 : la page confirme.
      const deleted = state.conversations.size;
      state.conversations.clear();
      for (const card of state.cards.values()) {
        if (card.status === "pending") card.status = "cancelled";
      }
      return json(200, { deleted });
    }
    const traceMatch = /^\/api\/v1\/assistant\/conversations\/([^/]+)\/messages\/([^/]+)\/trace$/.exec(path);
    if (traceMatch && request.method === "GET") {
      const trace = state.traces.get(traceMatch[2] ?? "");
      return trace === undefined
        ? json(404, { detail: "Aucune explication pour cette réponse." })
        : json(200, trace);
    }
    const match = /^\/api\/v1\/assistant\/conversations\/([^/]+)(\/messages)?$/.exec(path);
    const conversation = match?.[1] ? state.conversations.get(match[1]) : undefined;
    if (match && !conversation) {
      return json(404, { detail: "Conversation introuvable." });
    }
    if (conversation && !match?.[2] && request.method === "GET") {
      return json(200, { ...conversation, created_at: NOW, updated_at: NOW });
    }
    if (conversation && !match?.[2] && request.method === "DELETE") {
      state.conversations.delete(conversation.id);
      return new Response(null, { status: 204 });
    }
    if (conversation && match?.[2] && request.method === "POST") {
      if (state.failNextSend) {
        state.failNextSend = false;
        throw new TypeError("Failed to fetch");
      }
      const content = (body as { content: string }).content;
      if (conversation.messages.length === 0) {
        conversation.title = content.slice(0, 60);
      }
      const message = (role: "user" | "assistant", text: string, status: FakeMessage["status"]) => ({
        id: nextId(),
        role,
        content: text,
        status,
        model: role === "assistant" ? "claude-haiku-5-5" : null,
        cost_usd: null,
        created_at: NOW,
      });
      const reply = state.nextReply;
      // Comme le serveur : le message de l'utilisateur est enregistre des le debut du tour.
      conversation.messages.push(message("user", content, "ok"));
      const actions = (reply.actions ?? []).map((a) => ({ ...a }));
      const saved = { ...message("assistant", reply.chunks.join(""), reply.status), actions };
      for (const action of actions) {
        if (action.kind === "card" && action.confirmation_id) {
          state.cards.set(action.confirmation_id, action); // meme objet : son etat suit les clics
        }
      }
      return sse(
        [
          ...reply.chunks.map((t) => ({ event: "delta", data: { text: t } })),
          ...actions.map((a) => ({ event: a.kind === "card" ? "card" : "tool", data: { ...a } })),
        ],
        {
          event: "done",
          data: { message_id: saved.id, status: reply.status, budget_warning: reply.budgetWarning ?? false },
        },
        state.holdReply,
        () => conversation.messages.push(saved),
      );
    }
    // --- mes donnees (PR 41)
    if (path === "/api/v1/data/export" && request.method === "GET") {
      if (state.reauthStale) {
        return json(403, { detail: { code: "reauth_required", message: "Confirmez votre identite." } });
      }
      return new Response(JSON.stringify(state.exportBody), {
        status: 200,
        headers: {
          "content-type": "application/json",
          "content-disposition": 'attachment; filename="lorakus-export-2026-11-18.json"',
          "cache-control": "no-store",
        },
      });
    }
    // --- memoire (PR 36)
    if (path === "/api/v1/memory/search" && request.method === "GET") {
      const ids = state.semantic[url.searchParams.get("q") ?? ""] ?? [];
      return json(
        200,
        ids.map((id) => state.facts.find((f) => f.id === id)).filter((f) => f !== undefined),
      );
    }
    if (path === "/api/v1/memory/facts" && request.method === "GET") {
      return json(200, state.facts);
    }
    if (path === "/api/v1/memory/facts" && request.method === "POST") {
      const b = body as { content: string; category: FakeFact["category"] };
      if (state.facts.some((f) => f.content.toLowerCase() === b.content.toLowerCase())) {
        return json(409, { detail: { code: "duplicate", message: "Ce fait existe deja." } });
      }
      const created: FakeFact = {
        id: nextId(),
        content: b.content,
        category: b.category,
        status: "verified",
        source_kind: "manual",
        evidence: null,
        from_conversation: null,
        created_at: NOW,
        confirmed_at: NOW,
      };
      state.facts.unshift(created);
      return json(201, created);
    }
    const factMatch = /^\/api\/v1\/memory\/facts\/([^/]+)(\/confirm|\/reject)?$/.exec(path);
    if (factMatch) {
      const fact = state.facts.find((f) => f.id === factMatch[1]);
      if (!fact) {
        return json(404, { detail: "Fait introuvable." });
      }
      const edit = (body ?? {}) as { content?: string | null; category?: FakeFact["category"] | null };
      if (factMatch[2] === "/confirm") {
        fact.content = edit.content ?? fact.content;
        fact.category = edit.category ?? fact.category;
        fact.status = "verified";
        fact.confirmed_at = NOW;
        return json(200, fact);
      }
      if (factMatch[2] === "/reject" || request.method === "DELETE") {
        state.facts = state.facts.filter((f) => f.id !== fact.id);
        return new Response(null, { status: 204 });
      }
      if (request.method === "PATCH") {
        fact.content = edit.content ?? fact.content;
        fact.category = edit.category ?? fact.category;
        return json(200, fact);
      }
    }
    if (path === "/api/v1/memory/settings") {
      if (request.method === "PUT") {
        state.proposalsEnabled = (body as { propose_after_conversations: boolean }).propose_after_conversations;
      }
      return json(200, { propose_after_conversations: state.proposalsEnabled });
    }
    if (path === "/api/v1/memory/forget-all") {
      // Sans preuve d'identite depuis la PR 62 : la page confirme.
      const deleted = state.facts.length;
      state.facts = [];
      return json(200, { deleted });
    }
    if (path === "/api/v1/tools/confirmations" && request.method === "GET") {
      return state.waitingFails ? json(500, { detail: "Erreur interne." }) : json(200, state.waiting);
    }
    const retime = /^\/api\/v1\/tools\/confirmations\/([^/]+)\/retime$/.exec(path);
    if (retime && request.method === "POST") {
      const { day, hour } = body as Schemas["RetimeRequest"];
      if (`${day}T${hour}` <= state.remindersNow) return json(409, { detail: "Cette heure est déjà passée." });
      const lines = state.waiting.lines.map((line) =>
        line.confirmation_id === retime[1]
          ? { ...line, confirmation_id: nextId(), summary: `${line.label}, le ${day} à ${hour}`, problem: null, retimable: false }
          : line,
      );
      state.waiting = { ...state.waiting, lines };
      return json(200, {});
    }
    if (path === "/api/v1/tools/confirmations/decide" && request.method === "POST") {
      // Comme le serveur : refus d'abord, une ligne en echec n'arrete pas les autres, l'etat reel
      // est rendu, et la raison seulement si ce n'est pas l'etat demande.
      const { confirm, refuse } = body as { confirm: string[]; refuse: string[] };
      const decide = (id: string, choice: "confirmed" | "cancelled") => {
        const waits = state.waiting.lines.find((line) => line.confirmation_id === id);
        const card = state.cards.get(id) ?? (waits && { status: "pending", groupable: true });
        if (!card) return { confirmation_id: id, status: "expired", error: "Cette action n'est plus disponible." };
        let why = "Cette action n'est plus disponible (déjà traitée ou expirée).";
        if (card.status === "pending") {
          if (choice === "confirmed" && !card.groupable) why = "Cette action se confirme seule, sur sa propre carte.";
          else if (choice === "confirmed" && state.failingCards.has(id)) why = state.failingCards.get(id) ?? "";
          else {
            card.status = choice;
            const lines = state.waiting.lines.filter((line) => line !== waits);
            state.waiting = { ...state.waiting, lines };
          }
        }
        return { confirmation_id: id, status: card.status, error: card.status === choice ? null : why };
      };
      return json(200, [...refuse.map((id) => decide(id, "cancelled")), ...confirm.map((id) => decide(id, "confirmed"))]);
    }
    const cardMatch = /^\/api\/v1\/tools\/confirmations\/([^/]+)(\/cancel)?$/.exec(path);
    if (cardMatch && request.method === "POST") {
      const card = state.cards.get(cardMatch[1] ?? "");
      if (!card || card.status !== "pending") {
        return json(409, { detail: "Cette action n'est plus disponible (déjà traitée ou expirée)." });
      }
      if (cardMatch[2] === "/cancel") {
        card.status = "cancelled";
        return new Response(null, { status: 204 });
      }
      // Comme le serveur : une carte sensible demande une preuve recente, sauf les deux
      // suppressions confirmees par la carte seule (PR 62, ToolSpec.proof_exempt).
      if (card.risk === "sensitive" && !PROOF_EXEMPT.has(card.tool) && state.reauthStale) {
        return json(403, { detail: { code: "reauth_required", message: "Confirmez votre identite." } });
      }
      card.status = "confirmed";
      return json(200, { tool: card.tool, risk: card.risk, result: { message: "Fait." } });
    }
    if (path === "/api/v1/modules/calendars" && request.method === "PUT") {
      state.calendarsEnabled = true;
      return json(200, { id: "calendars", enabled: true, config: {} });
    }
    if (path.startsWith("/api/v1/calendars/") && !state.calendarsEnabled) {
      return json(404, { detail: "Module indisponible." });
    }
    if (path === "/api/v1/calendars/subscriptions" && request.method === "GET") {
      return json(200, state.subscriptions);
    }
    if (path === "/api/v1/calendars/subscriptions" && request.method === "POST") {
      const b = body as { name: string; url: string };
      if (!b.url.startsWith("https://")) {
        return json(422, { detail: "Adresse refusée : l'adresse doit commencer par https://." });
      }
      const created: FakeSubscription = {
        id: nextId(),
        name: b.name,
        hint: `${new URL(b.url).host}/…`,
        status: "pending",
        error: null,
        entries_count: 0,
        skipped_count: 0,
        truncated: false,
        last_attempt_at: null,
        last_success_at: null,
        next_sync_at: NOW,
        created_at: NOW,
      };
      state.subscriptions.push(created);
      return json(201, created);
    }
    const subscription = /^\/api\/v1\/calendars\/subscriptions\/([^/]+)(\/sync)?$/.exec(path);
    if (subscription) {
      const found = state.subscriptions.find((s) => s.id === subscription[1]);
      if (!found) return json(404, { detail: "Calendrier introuvable." });
      if (subscription[2] && request.method === "POST") {
        found.status = "pending";
        return json(202, found);
      }
      if (request.method === "DELETE") {
        state.subscriptions = state.subscriptions.filter((s) => s !== found);
        return new Response(null, { status: 204 });
      }
    }
    if (path === "/api/v1/modules/academic" && request.method === "PUT") {
      state.academicEnabled = true;
      return json(200, { id: "academic", enabled: true, config: {} });
    }
    const day = /^\/api\/v1\/planning\/days\/([0-9-]+)$/.exec(path);
    if (day && request.method === "DELETE") {
      const [, wanted = ""] = day;
      const today = state.today;
      if (today === null || today.day !== wanted || today.frame === null) {
        return json(404, { detail: "Aucun cadre pour ce jour." });
      }
      // Sans horaires donnés, le serveur propose les siens (D-AD).
      state.today = {
        ...today,
        frame: {
          off: false,
          proposed: true,
          starts_at: "2026-11-18T07:00:00Z",
          ends_at: "2026-11-18T09:15:00Z",
          breaks: [],
        },
        note: "Lorakus te propose de 10 h à 12 h 15.",
        plan: [],
        planned_minutes: 0,
        unplanned: [],
      };
      state.clearedDays.push(wanted);
      return new Response(null, { status: 204 });
    }
    if (path === "/api/v1/planning/today" && request.method === "GET") {
      return state.today ? json(200, state.today) : json(403, { detail: "Refusé." });
    }
    if (path === "/api/v1/planning/next" && request.method === "GET") {
      if (state.next === null) throw new TypeError("Failed to fetch");
      return json(200, state.next);
    }
    if (path === "/api/v1/modules/projects" && request.method === "PUT") {
      state.projectsEnabled = true;
      return json(200, { id: "projects", enabled: true, config: {} });
    }
    if (path === "/api/v1/modules/revision" && request.method === "PUT") {
      state.revisionEnabled = true;
      return json(200, { id: "revision", enabled: true, config: {} });
    }
    if (path.startsWith("/api/v1/revision/")) {
      if (!state.revisionEnabled) return json(404, { detail: "Module indisponible." });
      if (path.endsWith("/done")) {
        state.revision = { ...state.revision, done_today: true };
        state.reminders = state.reminders.filter((r) => r.module !== "revision");
      } else if (request.method === "PUT") {
        const wanted = body as Schemas["RevisionSettingsIn"];
        if (wanted.url && !wanted.url.startsWith("https://")) {
          return json(422, { detail: "Lien refusé : l'adresse doit commencer par https://." });
        }
        state.revision = {
          ...state.revision,
          ...wanted,
          url: wanted.url ?? null,
          next_at: wanted.enabled ? "2026-11-26T15:00:00Z" : null,
        };
      }
      return json(200, state.revision);
    }
    if (path.startsWith("/api/v1/projects/")) {
      return projects(request.method, path, url.searchParams, body);
    }
    if (path === "/api/v1/speech" && request.method === "GET") {
      return json(200, { available: state.speechAvailable, max_seconds: state.speechMaxSeconds });
    }
    // Capture rapide (PR 62) : le Core range l'idee dans la boite du module projects.
    if (path === "/api/v1/capture" && request.method === "POST") {
      state.captures.push((body as { text: string }).text);
      if (!state.projectsEnabled) {
        return json(409, { detail: "La boîte à idées est désactivée (module Projets) : rien n'a été noté." });
      }
      const noted = projects("POST", "/api/v1/projects/ideas", url.searchParams, body);
      if (!noted.ok) return noted;
      const text = (body as { text: string }).text.trim();
      return json(201, { message: `Idée notée dans ta boîte : « ${text} »` });
    }
    if (path.startsWith("/api/v1/academic/")) {
      return academic(request.method, path, url.searchParams, body);
    }
    if (path === "/api/v1/telegram") {
      if (request.method === "GET") return json(200, state.telegram);
      if (request.method === "PUT") {
        if (!state.telegram.linked) return json(404, { detail: "Aucun compte Telegram lié." });
        state.telegram = { ...state.telegram, notify: (body as { notify: boolean }).notify };
        return json(200, state.telegram);
      }
      if (request.method === "DELETE") {
        const was = state.telegram.linked;
        state.telegram = { ...state.telegram, linked: false, notify: false, linked_at: null };
        return new Response(null, { status: was ? 204 : 404 });
      }
    }
    if (path === "/api/v1/telegram/code" && request.method === "POST") {
      if (!state.telegram.available) return json(409, { detail: "Le bot Telegram n'est pas configuré." });
      if (state.telegramLinkOnCode) {
        state.telegram = { ...state.telegram, linked: true, linked_at: "2026-11-23T09:01:00Z" };
      }
      return json(201, { code: "K7QM-2XPH", expires_at: "2026-11-23T06:10:00Z" });
    }
    if (path === "/api/v1/preparations" && request.method === "GET") {
      return json(200, state.preparations);
    }
    const consulted = /^\/api\/v1\/preparations\/([^/]+)\/consulted$/.exec(path);
    if (consulted && request.method === "POST") {
      const before = state.preparations.length;
      state.preparations = state.preparations.filter((p) => p.id !== consulted[1]);
      return state.preparations.length < before
        ? new Response(null, { status: 204 })
        : json(404, { detail: "Préparation inconnue." });
    }
    if (path === "/api/v1/reminders" && request.method === "GET") {
      if (state.upcoming === null) throw new TypeError("Failed to fetch");
      return json(200, state.upcoming);
    }
    const planned = /^\/api\/v1\/reminders\/([^/]+)$/.exec(path);
    if (planned && state.upcoming) {
      const found = state.upcoming.upcoming.find((r) => r.id === planned[1]);
      if (!found) return json(404, { detail: "Rappel introuvable." });
      const others = state.upcoming.upcoming.filter((r) => r !== found);
      if (request.method === "DELETE") {
        state.upcoming = { ...state.upcoming, upcoming: others };
        return new Response(null, { status: 204 });
      }
      const { date, time } = body as Schemas["ReminderMoveIn"];
      if (`${date}T${time}` <= state.remindersNow) return json(422, { detail: "Cette heure est déjà passée." });
      const moved = { ...found, id: nextId(), at: `${date}T${time}:00Z`, date, time, when: `le ${date} à ${time}` };
      const upcoming = [...others, moved].sort((a, b) => a.at.localeCompare(b.at));
      state.upcoming = { ...state.upcoming, upcoming };
      return json(200, moved);
    }
    if (path === "/api/v1/notifications/cards" && request.method === "GET") {
      return json(200, state.reminders);
    }
    const reminder = /^\/api\/v1\/notifications\/cards\/([^/]+)\/(seen|close|started|later|why)$/.exec(path);
    if (reminder) {
      const [, id = "", action = ""] = reminder;
      if (action === "why") {
        const why = state.reminderWhy.get(id);
        return why ? json(200, why) : json(404, { detail: "Carte inconnue." });
      }
      const detail = state.reminderDetails.get(id);
      const suggested = state.next?.some((t) => t.signal_id === id) ?? false;
      if (!detail && !suggested && !state.reminders.some((r) => r.id === id) && !state.postponed.includes(id)) {
        return json(404, { detail: "Carte inconnue." });
      }
      if (detail && (action === "close" || action === "started")) {
        state.reminderDetails.set(id, { ...detail, state: "closed", returns_at: null });
      } else if (action === "later") {
        const found = state.later(text ? (JSON.parse(text) as { hour: string | null }).hour : null);
        if (found === null) return json(422, { detail: "Ce rappel s'arrête avant cette heure." });
        if (detail) state.reminderDetails.set(id, { ...detail, returns_at: found.returns_at });
        state.postponed.push(id);
        state.reminders = state.reminders.filter((r) => r.id !== id);
        return json(200, found);
      }
      if (action !== "seen") {
        state.reminders = state.reminders.filter((r) => r.id !== id);
      }
      return new Response(null, { status: 204 });
    }
    const opened = /^\/api\/v1\/notifications\/cards\/([^/]+)$/.exec(path);
    if (opened && request.method === "GET") {
      const detail = state.reminderDetails.get(opened[1] ?? "");
      return detail ? json(200, detail) : json(404, { detail: "Carte inconnue." });
    }
    // « Je commence » sans rappel : seulement noté.
    if (/^\/api\/v1\/planning\/tasks\/[^/]+\/started$/.test(path) && request.method === "POST") {
      return new Response(null, { status: 204 });
    }
    const undone = /^\/api\/v1\/planning\/tasks\/([^/]+)\/reopen$/.exec(path);
    if (undone && request.method === "POST") {
      const restore = state.finished.get(undone[1] ?? "");
      if (!restore) return json(404, { detail: "Tâche inconnue." });
      restore();
      return new Response(null, { status: 204 });
    }
    const finished = /^\/api\/v1\/planning\/tasks\/([^/]+)\/complete$/.exec(path);
    if (finished && request.method === "POST") {
      const { next, today, reminderDetails } = state;
      const details = new Map(reminderDetails);
      state.finished.set(finished[1] ?? "", () => {
        Object.assign(state, { next, today, reminderDetails: details });
      });
      const exam = state.assessments.find((a) => a.sessions?.next_id === finished[1]);
      if (exam?.sessions) {
        const before = exam.sessions;
        exam.sessions = { ...before, done: before.done + 1, next_id: `${String(finished[1])}+` };
        state.finished.set(finished[1] ?? "", () => {
          exam.sessions = before;
        });
        return new Response(null, { status: 204 });
      }
      if (state.next?.some((t) => t.id === finished[1])) {
        state.next = state.next.filter((t) => t.id !== finished[1]);
        return new Response(null, { status: 204 });
      }
      const day = state.today;
      if (day && [...day.plan.map((b) => b.task), ...day.overdue, ...day.upcoming].some((t) => t.id === finished[1])) {
        const open = (t: { id: string }) => t.id !== finished[1];
        state.today = {
          ...day,
          plan: day.plan.filter((b) => open(b.task)),
          unplanned: day.unplanned.filter((u) => open(u.task)),
          overdue: day.overdue.filter(open),
          upcoming: day.upcoming.filter(open),
          unestimated: day.unestimated.filter(open),
        };
        return new Response(null, { status: 204 });
      }
      const detail = [...state.reminderDetails.values()].find((d) => d.task?.id === finished[1]);
      if (!detail) return json(404, { detail: "Tâche inconnue." });
      state.reminderDetails.set(detail.id, { ...detail, state: "done" });
      return new Response(null, { status: 204 });
    }
    if (path === "/api/v1/notifications/push" && request.method === "GET") {
      return json(200, {
        available: state.pushKey !== null,
        public_key: state.pushKey,
        devices: state.devices,
        max_devices: 10,
      });
    }
    if (path === "/api/v1/notifications/push/devices" && request.method === "POST") {
      const b = body as { endpoint: string; label: string };
      if (!b.endpoint.startsWith("https://fcm.googleapis.com/")) {
        return json(422, { detail: "Service de notification inconnu." });
      }
      const device: FakeDevice = {
        id: nextId(),
        label: b.label,
        service: "fcm.googleapis.com",
        created_at: "2026-11-23T08:00:00Z",
        last_success_at: null,
      };
      state.devices.push(device);
      return json(201, device);
    }
    const device = /^\/api\/v1\/notifications\/push\/devices\/([^/]+)$/.exec(path);
    if (device && request.method === "DELETE") {
      const before = state.devices.length;
      state.devices = state.devices.filter((d) => d.id !== device[1]);
      return new Response(null, { status: state.devices.length < before ? 204 : 404 });
    }
    if (path === "/api/v1/notifications/push/test" && request.method === "POST") {
      return state.devices.length > 0
        ? new Response(null, { status: 202 })
        : json(409, { detail: "Aucun appareil abonné." });
    }
    if (path === "/api/v1/auth/reauth") {
      const ok = (body as { password: string }).password === state.password;
      if (ok) {
        state.reauthStale = false;
      }
      return new Response(null, { status: ok ? 204 : 401 });
    }
    return json(404, { detail: `route inconnue du faux backend : ${request.method} ${path}` });
  };

  // Module academic : memes regles que le serveur pour ce que la page affiche (retard et jours
  // restants calcules ici, doublons refuses, cours emportant ses evaluations).
  const daysLeft = (due: string | null) =>
    due === null
      ? null
      : Math.round((Date.parse(`${due}T00:00:00Z`) - Date.parse(`${state.academicToday}T00:00:00Z`)) / 86_400_000);
  const assessmentOut = (a: FakeAssessment) => ({
    ...a,
    course_name: state.courses.find((c) => c.id === a.course_id)?.name ?? null,
    overdue: a.status === "open" && (daysLeft(a.due_on) ?? 0) < 0,
    days_left: daysLeft(a.due_on),
  });
  const duplicate = (courseId: string | null, title: string, due: string | null, except?: string) =>
    state.assessments.some(
      (a) =>
        a.id !== except &&
        a.status === "open" &&
        a.course_id === courseId &&
        a.due_on === due &&
        a.title.toLowerCase() === title.toLowerCase(),
    );
  const DUPLICATE = { detail: "Cette évaluation existe déjà, avec la même échéance." };

  function academic(method: string, path: string, query: URLSearchParams, body: unknown): Response {
    if (!state.academicEnabled) {
      return json(404, { detail: "Module indisponible." });
    }
    if (path === "/api/v1/academic/courses" && method === "GET") {
      const sorted = [...state.courses].sort((a, b) => a.name.localeCompare(b.name, "fr"));
      return json(
        200,
        sorted.map((c) => ({
          ...c,
          open_assessments: state.assessments.filter((a) => a.course_id === c.id && a.status === "open").length,
        })),
      );
    }
    if (path === "/api/v1/academic/courses" && method === "POST") {
      const name = (body as { name: string }).name.trim();
      const key = (text: string) => text.toLowerCase().replace(/(\p{L})[\s-]+(?=\d)/gu, "$1");
      if (state.courses.some((c) => key(c.name) === key(name))) {
        return json(422, { detail: "Tu as déjà un cours de ce nom." });
      }
      const created: FakeCourse = { id: nextId(), name };
      state.courses.push(created);
      return json(201, { ...created, open_assessments: 0 });
    }
    const course = /^\/api\/v1\/academic\/courses\/([^/]+)$/.exec(path);
    if (course && method === "DELETE") {
      if (!state.courses.some((c) => c.id === course[1])) return json(404, { detail: "Cours introuvable." });
      state.courses = state.courses.filter((c) => c.id !== course[1]);
      state.assessments = state.assessments.filter((a) => a.course_id !== course[1]);
      return new Response(null, { status: 204 });
    }
    if (path === "/api/v1/academic/assessments" && method === "GET") {
      const wanted = query.get("state") ?? "open";
      const rows = state.assessments.filter((a) => a.status === wanted);
      rows.sort((a, b) =>
        wanted === "open"
          ? (a.due_on ?? "9999").localeCompare(b.due_on ?? "9999")
          : (b.completed_at ?? "").localeCompare(a.completed_at ?? ""),
      );
      return json(200, rows.map(assessmentOut));
    }
    if (path === "/api/v1/academic/assessments" && method === "POST") {
      const b = body as Omit<FakeAssessment, "id" | "status" | "completed_at">;
      if (b.course_id && !state.courses.some((c) => c.id === b.course_id)) return json(404, { detail: "Cours introuvable." });
      if (duplicate(b.course_id, b.title, b.due_on)) return json(422, DUPLICATE);
      const created: FakeAssessment = { ...b, id: nextId(), status: "open", completed_at: null };
      state.assessments.push(created);
      return json(201, assessmentOut(created));
    }
    const revised = /^\/api\/v1\/academic\/assessments\/([^/]+)\/sessions$/.exec(path);
    if (revised && method === "PUT") {
      const exam = state.assessments.find((a) => a.id === revised[1]);
      if (!exam) return json(404, { detail: "Évaluation introuvable." });
      const { planned } = body as { planned: boolean };
      const done = exam.sessions?.done ?? 0;
      exam.sessions = planned
        ? { total: 4, done, next_id: "s1", next_on: state.academicToday, removable: true, can_plan: false, follows: true }
        : { total: done, done, next_id: null, next_on: null, removable: false, can_plan: true, follows: false };
      return json(200, assessmentOut(exam));
    }
    const one = /^\/api\/v1\/academic\/assessments\/([^/]+)(\/complete|\/reopen)?$/.exec(path);
    const found = one ? state.assessments.find((a) => a.id === one[1]) : undefined;
    if (one && !found) return json(404, { detail: "Évaluation introuvable." });
    if (one && found) {
      if (one[2] === "/reopen" && method === "POST") {
        if (found.status === "open") return json(422, { detail: "Cette évaluation est déjà à faire." });
        if (duplicate(found.course_id, found.title, found.due_on, found.id)) return json(422, DUPLICATE);
        Object.assign(found, { status: "open", completed_at: null, actual_minutes: null });
        return json(200, assessmentOut(found));
      }
      if (one[2] && method === "POST") {
        if (found.status === "done") return json(422, { detail: "Cette évaluation est déjà terminée." });
        const sent = body as { actual_minutes?: number } | null;
        found.status = "done";
        found.completed_at = `${state.academicToday}T12:00:00Z`;
        found.actual_minutes = sent?.actual_minutes ?? null;
        return json(200, assessmentOut(found));
      }
      if (method === "PUT") {
        const b = body as Pick<FakeAssessment, "course_id" | "kind" | "title" | "due_on" | "weight" | "estimate_minutes">;
        if (duplicate(b.course_id, b.title, b.due_on, found.id)) return json(422, DUPLICATE);
        Object.assign(found, b);
        return json(200, assessmentOut(found));
      }
      if (method === "DELETE") {
        state.assessments = state.assessments.filter((a) => a !== found);
        return new Response(null, { status: 204 });
      }
    }
    return json(404, { detail: `route inconnue du faux backend : ${method} ${path}` });
  }

  // Module projects (PR 51) : memes regles que le serveur pour ce que la page affiche.
  const NOW_ISO = "2026-11-18T12:00:00Z";
  function counted(project: FakeProject): FakeProject {
    return {
      ...project,
      open_tasks: project.tasks.filter((t) => t.status === "open").length,
      done_tasks: project.tasks.filter((t) => t.status === "done").length,
    };
  }
  function projects(method: string, path: string, query: URLSearchParams, body: unknown): Response {
    if (!state.projectsEnabled) return json(404, { detail: "Module indisponible." });
    if (path === "/api/v1/projects/ideas" && method === "GET") {
      return json(200, state.ideas.filter((i) => i.status === (query.get("state") ?? "inbox")));
    }
    if (path === "/api/v1/projects/ideas" && method === "POST") {
      const text = (body as { text: string }).text.trim();
      if (state.ideas.some((i) => i.status === "inbox" && i.text.toLowerCase() === text.toLowerCase())) {
        return json(422, { detail: "Cette idée est déjà dans ta boîte." });
      }
      const created: FakeIdea = { id: nextId(), text, status: "inbox", created_at: NOW_ISO };
      state.ideas.unshift(created);
      return json(201, created);
    }
    const idea = /^\/api\/v1\/projects\/ideas\/([^/]+)\/archive$/.exec(path);
    if (idea && method === "POST") {
      const found = state.ideas.find((i) => i.id === idea[1]);
      if (!found) return json(404, { detail: "Idée introuvable." });
      found.status = "archived";
      return json(200, found);
    }
    const oneIdea = /^\/api\/v1\/projects\/ideas\/([^/]+)$/.exec(path);
    if (oneIdea && method === "PUT") {
      const text = (body as { text: string }).text.trim();
      const found = state.ideas.find((i) => i.id === oneIdea[1]);
      if (!found) return json(404, { detail: "Idée introuvable." });
      if (state.ideas.some((i) => i !== found && i.status === "inbox" && i.text.toLowerCase() === text.toLowerCase())) {
        return json(422, { detail: "Cette idée est déjà dans ta boîte." });
      }
      found.text = text;
      return json(200, found);
    }
    if (oneIdea && method === "DELETE") {
      if (!state.ideas.some((i) => i.id === oneIdea[1])) return json(404, { detail: "Idée introuvable." });
      state.ideas = state.ideas.filter((i) => i.id !== oneIdea[1]);
      return new Response(null, { status: 204 });
    }
    if (path === "/api/v1/projects/projects" && method === "GET") {
      return json(200, state.projects.filter((p) => p.status === (query.get("state") ?? "active")).map(counted));
    }
    if (path === "/api/v1/projects/projects" && method === "POST") {
      const b = body as { name: string; description?: string | null; idea_id?: string | null };
      const name = b.name.trim();
      if (state.projects.some((p) => p.name.toLowerCase() === name.toLowerCase())) {
        return json(422, { detail: "Tu as déjà un projet de ce nom." });
      }
      const fromIdea = b.idea_id ? state.ideas.find((i) => i.id === b.idea_id) : undefined;
      if (b.idea_id && !fromIdea) return json(404, { detail: "Idée introuvable." });
      state.ideas = state.ideas.filter((i) => i !== fromIdea);
      const created: FakeProject = {
        id: nextId(),
        name,
        description: b.description ?? fromIdea?.text ?? null,
        status: "active",
        open_tasks: 0,
        done_tasks: 0,
        idle_days: null,
        last_activity_at: NOW_ISO,
        finished_at: null,
        tasks: [],
        progress: [],
      };
      state.projects.push(created);
      return json(201, created);
    }
    const one = /^\/api\/v1\/projects\/projects\/([^/]+)(\/finish|\/reopen|\/tasks|\/progress)?$/.exec(path);
    const project = one ? state.projects.find((p) => p.id === one[1]) : undefined;
    if (one && !project) return json(404, { detail: "Projet introuvable." });
    if (one && project) {
      if (one[2] === "/finish" && method === "POST") {
        project.status = "done";
        project.finished_at = NOW_ISO;
        project.idle_days = null;
        for (const t of project.tasks.filter((t) => t.status === "open")) {
          t.status = "done";
          t.completed_at = NOW_ISO;
        }
        return json(200, counted(project));
      }
      if (one[2] === "/reopen" && method === "POST") {
        if (project.status === "active") return json(422, { detail: "Ce projet est déjà en cours." });
        for (const t of project.tasks.filter((t) => t.completed_at === project.finished_at)) {
          t.status = "open";
          t.completed_at = null;
        }
        project.status = "active";
        project.finished_at = null;
        return json(200, counted(project));
      }
      if (!one[2] && method === "PUT") {
        const b = body as { name: string; description: string | null };
        const name = b.name.trim();
        if (state.projects.some((p) => p !== project && p.name.toLowerCase() === name.toLowerCase())) {
          return json(422, { detail: "Tu as déjà un projet de ce nom." });
        }
        Object.assign(project, { name, description: b.description });
        return json(200, counted(project));
      }
      if (one[2] === "/tasks" && method === "POST") {
        const b = body as { title: string; due_on: string | null; estimate_minutes: number | null };
        const title = b.title.trim();
        if (project.tasks.some((t) => t.status === "open" && t.title.toLowerCase() === title.toLowerCase())) {
          return json(422, { detail: "Cette tâche est déjà ouverte dans ce projet." });
        }
        project.tasks.push({
          id: nextId(),
          title,
          status: "open",
          due_on: b.due_on,
          overdue: b.due_on !== null && b.due_on < "2026-11-18",
          estimate_minutes: b.estimate_minutes,
          completed_at: null,
        });
        project.idle_days = null;
        return json(201, counted(project));
      }
      if (one[2] === "/progress" && method === "POST") {
        const text = (body as { text: string }).text.trim();
        if (project.progress[0]?.text.toLowerCase() === text.toLowerCase()) {
          return json(422, { detail: "C'est déjà noté pour ce projet." });
        }
        project.progress.unshift({ id: nextId(), text, created_at: NOW_ISO });
        project.idle_days = null;
        return json(201, counted(project));
      }
      if (!one[2] && method === "DELETE") {
        state.projects = state.projects.filter((p) => p !== project);
        return new Response(null, { status: 204 });
      }
    }
    const task = /^\/api\/v1\/projects\/tasks\/([^/]+)\/complete$/.exec(path);
    if (task && method === "POST") {
      const owner = state.projects.find((p) => p.tasks.some((t) => t.id === task[1]));
      const found = owner?.tasks.find((t) => t.id === task[1]);
      if (!owner || !found) return json(404, { detail: "Tâche introuvable." });
      found.status = "done";
      found.completed_at = NOW_ISO;
      owner.idle_days = null;
      return json(200, counted(owner));
    }
    const again = /^\/api\/v1\/projects\/tasks\/([^/]+)\/reopen$/.exec(path);
    if (again && method === "POST") {
      const owner = state.projects.find((p) => p.tasks.some((t) => t.id === again[1]));
      const found = owner?.tasks.find((t) => t.id === again[1]);
      if (!owner || !found) return json(404, { detail: "Tâche introuvable." });
      if (found.status === "open") return json(422, { detail: "Cette tâche est déjà à faire." });
      if (owner.tasks.some((t) => t.status === "open" && t.title.toLowerCase() === found.title.toLowerCase())) {
        return json(422, { detail: "Cette tâche est déjà ouverte dans ce projet." });
      }
      Object.assign(found, { status: "open", completed_at: null });
      Object.assign(owner, { status: "active", finished_at: null });
      return json(200, counted(owner));
    }
    const point = /^\/api\/v1\/projects\/progress\/([^/]+)$/.exec(path);
    if (point && method === "DELETE") {
      const owner = state.projects.find((p) => p.progress.some((n) => n.id === point[1]));
      if (!owner) return json(404, { detail: "Point d'avancement introuvable." });
      owner.progress = owner.progress.filter((n) => n.id !== point[1]);
      return new Response(null, { status: 204 });
    }
    const oneTask = /^\/api\/v1\/projects\/tasks\/([^/]+)$/.exec(path);
    if (oneTask && method === "PUT") {
      const b = body as { title: string; due_on: string | null; estimate_minutes: number | null };
      const owner = state.projects.find((p) => p.tasks.some((t) => t.id === oneTask[1]));
      const found = owner?.tasks.find((t) => t.id === oneTask[1]);
      if (!owner || !found) return json(404, { detail: "Tâche introuvable." });
      const title = b.title.trim();
      if (owner.tasks.some((t) => t !== found && t.status === "open" && t.title.toLowerCase() === title.toLowerCase())) {
        return json(422, { detail: "Cette tâche est déjà ouverte dans ce projet." });
      }
      Object.assign(found, { ...b, title, overdue: b.due_on !== null && b.due_on < "2026-11-18" });
      return json(200, counted(owner));
    }
    if (oneTask && method === "DELETE") {
      const owner = state.projects.find((p) => p.tasks.some((t) => t.id === oneTask[1]));
      if (!owner) return json(404, { detail: "Tâche introuvable." });
      owner.tasks = owner.tasks.filter((t) => t.id !== oneTask[1]);
      return new Response(null, { status: 204 });
    }
    return json(404, { detail: `route inconnue du faux backend : ${method} ${path}` });
  }

  vi.stubGlobal("fetch", vi.fn(handler));
  return state;
}
