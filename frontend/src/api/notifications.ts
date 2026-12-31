/**
 * Notifications (P5, ADR 0042) : les rappels de Ma journée (niveau 1), leur
 * explication (« Pourquoi ? »), et les appareils qui reçoivent les notifications (niveau 2,
 * Web Push). Tout est décidé par le serveur ; ici, on lit et on répond aux cartes.
 */
import { ApiError, api, type Schemas } from "./client";

export type Reminder = Schemas["ReminderOut"];
export type ReminderDetail = Schemas["ReminderDetailOut"];
export type ReminderTask = Schemas["ReminderTaskOut"];
export type ReminderWhy = Schemas["ReminderWhyOut"];
export type PushInfo = Schemas["PushInfoOut"];
export type PushDevice = Schemas["PushDeviceOut"];
export type CardAction = "seen" | "close" | "started";
/** Ce qui suit un « Plus tard » : retour de la carte, raison de l'heure, vraie notification. */
export type Comeback = Schemas["LaterOut"];

export async function listReminders(): Promise<Reminder[]> {
  const { data, response, error } = await api.GET("/api/v1/notifications/cards");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Page de l'application visée par un rappel, autre que Ma journée où sa carte est déjà. */
export function reminderPage(url: string): string | null {
  return /^\/[a-z]/.test(url) && url !== "/today" ? url : null;
}

/** Un seul rappel, même fermé ou expiré, et sa tâche telle qu'elle est maintenant. */
export async function getReminder(id: string): Promise<ReminderDetail> {
  const { data, response, error } = await api.GET("/api/v1/notifications/cards/{card_id}", {
    params: { path: { card_id: id } },
  });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** « seen » : affichée ; « close » : OK ; « started » : « Je commence » sa tâche. Aucune notification ne suivra. */
export async function answerReminder(id: string, action: CardAction): Promise<void> {
  const { response, error } = await api.POST("/api/v1/notifications/cards/{card_id}/{action}", {
    params: { path: { card_id: id, action } },
  });
  if (!response.ok) {
    throw new ApiError(response.status, error);
  }
}

/** « Plus tard » : une nouvelle notification, à l'heure que Lorakus choisit ou à `hour`. */
export async function postponeReminder(id: string, hour?: string): Promise<Comeback> {
  const { data, response, error } = await api.POST("/api/v1/notifications/cards/{card_id}/later", {
    params: { path: { card_id: id } },
    ...(hour === undefined ? {} : { body: { hour } }),
  });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export async function explainReminder(id: string): Promise<ReminderWhy> {
  const { data, response, error } = await api.GET("/api/v1/notifications/cards/{card_id}/why", {
    params: { path: { card_id: id } },
  });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export async function getPushInfo(): Promise<PushInfo> {
  const { data, response, error } = await api.GET("/api/v1/notifications/push");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Abonnement rendu par le navigateur (PushSubscription.toJSON()). */
export interface BrowserSubscription {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}

export async function registerDevice(subscription: BrowserSubscription, label: string): Promise<PushDevice> {
  const { data, response, error } = await api.POST("/api/v1/notifications/push/devices", {
    body: { endpoint: subscription.endpoint, keys: subscription.keys, label },
  });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export async function removeDevice(id: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/notifications/push/devices/{device_id}", {
    params: { path: { device_id: id } },
  });
  if (!response.ok && response.status !== 404) {
    throw new ApiError(response.status, error);
  }
}

export async function sendTestNotification(): Promise<void> {
  const { response, error } = await api.POST("/api/v1/notifications/push/test");
  if (!response.ok) {
    throw new ApiError(response.status, error);
  }
}
