/**
 * Ma journee (PR 47 et 49) : cadre du jour, agenda, plan propose, retards, echeances. Tout est
 * calcule par le serveur dans le fuseau du compte ; le plan est une proposition, jamais ecrite
 * a l'agenda. Le cadre du jour se donne en le disant a Lorakus (carte de confirmation) ; ici,
 * on peut seulement l'effacer.
 */
import { ApiError, RefusedError, api, type Schemas } from "./client";

export type Today = Schemas["TodayOut"];
export type AgendaEntry = Schemas["AgendaEntryOut"];
export type PlanBlock = Schemas["PlanBlockOut"];
export type PlannedTask = Schemas["TaskOut"];
export type NextTask = Schemas["NextTaskOut"];
export type DayFrame = Schemas["FrameOut"];
export type DayBreak = Schemas["BreakOut"];

export async function getToday(): Promise<Today> {
  const { data, response, error } = await api.GET("/api/v1/planning/today");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** « Quoi faire ? » (PR 65b) : cinq tâches au plus, la première à commencer d'abord. */
export async function getNext(): Promise<NextTask[]> {
  const { data, response, error } = await api.GET("/api/v1/planning/next");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

/** Efface le cadre d'un jour (`day` : AAAA-MM-JJ) : plus aucun créneau proposé ce jour-là. */
export async function clearDay(day: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/planning/days/{day}", {
    params: { path: { day } },
  });
  if (!response.ok) {
    throw new ApiError(response.status, error);
  }
}

/** « Je commence » une tâche sans rappel : aucune notification ne l'interrompt pendant sa durée. */
export async function startTask(id: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/planning/tasks/{task_id}/started", {
    params: { path: { task_id: id } },
  });
  if (!response.ok) {
    throw new ApiError(response.status, error);
  }
}

/** Termine une tâche et ses étapes ; `actualMinutes` : le temps passé, s'il est donné. */
export async function completeTask(id: string, actualMinutes: number | null): Promise<void> {
  const { response, error } = await api.POST("/api/v1/planning/tasks/{task_id}/complete", {
    params: { path: { task_id: id } },
    body: { actual_minutes: actualMinutes },
  });
  if (!response.ok) {
    throw new ApiError(response.status, error);
  }
}

/** Remet à faire une tâche terminée par erreur, avec les étapes terminées en même temps (D-AH). */
export async function reopenTask(id: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/planning/tasks/{task_id}/reopen", {
    params: { path: { task_id: id } },
  });
  if (response.ok) return;
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (response.status === 422 && typeof detail === "string") throw new RefusedError(detail);
  throw new ApiError(response.status, error);
}
