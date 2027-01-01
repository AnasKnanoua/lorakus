/**
 * Reglages du compte : prevenir au debut de chaque tache prevue (D-AJ) et pendant le temps libre
 * (D-AK), et le fuseau horaire (PR 44), seul fuseau utilise par Lorakus pour dire « aujourd'hui » et pour les travaux de
 * nuit (ADR 0018).
 */
import { ApiError, api, type Schemas } from "./client";

export type AccountSettings = Schemas["AccountSettingsOut"];

export async function getAccountSettings(): Promise<AccountSettings> {
  const { data, response, error } = await api.GET("/api/v1/account/settings");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export async function setTimezone(timezone: string): Promise<AccountSettings> {
  const { data, response, error } = await api.PUT("/api/v1/account/timezone", {
    body: { timezone },
  });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Une notification au début de chaque tâche d'une journée acceptée. */
export async function setPlannedStarts(enabled: boolean): Promise<AccountSettings> {
  const { data, response, error } = await api.PUT("/api/v1/account/planned-starts", { body: { enabled } });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Sans journée acceptée, une chose à commencer quand il y a du temps libre. */
export async function setFreeTimeInvites(enabled: boolean): Promise<AccountSettings> {
  const { data, response, error } = await api.PUT("/api/v1/account/free-time-invites", { body: { enabled } });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export type ChatAI = Schemas["ChatAIOut"];

/** Qui répond dans le chat, et si chacun marche (ADR 0047). */
export async function getChatAI(): Promise<ChatAI> {
  const { data, response, error } = await api.GET("/api/v1/account/chat-ai");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export async function setChatAI(choice: ChatAI["choice"]): Promise<ChatAI> {
  const { data, response, error } = await api.PUT("/api/v1/account/chat-ai", { body: { choice } });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Fuseau de l'appareil (nom IANA), ou null si le navigateur ne le donne pas. */
export function deviceTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}
