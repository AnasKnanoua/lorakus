/**
 * Page « Rappels » : ceux demandés dans le chat ou sur Telegram, pas encore partis, et ceux qui
 * reviennent. Les phrases (`when`) sont écrites par le serveur, dans le fuseau du compte.
 */
import { ApiError, api, type Schemas } from "./client";

export type Upcoming = Schemas["UpcomingReminderOut"];
export type Reminders = Schemas["RemindersOut"];

/** Déjà parti, ou annulé ailleurs (404) : il n'y a plus rien à changer. */
export class ReminderGoneError extends Error {
  constructor() {
    super("rappel déjà parti ou annulé");
    this.name = "ReminderGoneError";
  }
}

/** Refus lisible du serveur : heure passée, trop loin, doublon. */
export class ReminderRefusedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ReminderRefusedError";
  }
}

export async function listUpcoming(): Promise<Reminders> {
  const { data, response, error } = await api.GET("/api/v1/reminders");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Change le jour et l'heure, dits dans le fuseau du compte. Le rappel rendu a un nouvel identifiant. */
export async function moveReminder(id: string, date: string, time: string): Promise<Upcoming> {
  const { data, response, error } = await api.PATCH("/api/v1/reminders/{reminder_id}", {
    params: { path: { reminder_id: id } },
    body: { date, time },
  });
  if (data !== undefined) return data;
  if (response.status === 404) throw new ReminderGoneError();
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (response.status === 422 && typeof detail === "string") throw new ReminderRefusedError(detail);
  throw new ApiError(response.status, error);
}

export async function cancelReminder(id: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/reminders/{reminder_id}", {
    params: { path: { reminder_id: id } },
  });
  if (response.status === 404) throw new ReminderGoneError();
  if (!response.ok) {
    throw new ApiError(response.status, error);
  }
}
