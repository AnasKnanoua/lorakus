/**
 * Rappel quotidien de révision (module revision) : l'heure, les jours et le lien d'une page
 * extérieure. Lorakus rappelle et ouvre la page ; il ne contient pas les révisions.
 */
import { ApiError, ModuleDisabledError, api, type Schemas } from "./client";

export type RevisionSettings = Schemas["RevisionSettingsOut"];
export type RevisionDraft = Schemas["RevisionSettingsIn"];

/** Refus lisible renvoyé par le serveur (lien, jours). */
export class RevisionRefusedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "RevisionRefusedError";
  }
}

export async function getRevision(): Promise<RevisionSettings> {
  const { data, response, error } = await api.GET("/api/v1/revision/settings");
  if (response.status === 404) throw new ModuleDisabledError("revision");
  if (data === undefined) throw new ApiError(response.status, error);
  return data;
}

export async function saveRevision(draft: RevisionDraft): Promise<RevisionSettings> {
  const { data, response, error } = await api.PUT("/api/v1/revision/settings", { body: draft });
  if (data !== undefined) return data;
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (response.status === 422) {
    throw new RevisionRefusedError(typeof detail === "string" ? detail : "Saisie refusée : vérifie les champs.");
  }
  throw new ApiError(response.status, error);
}

export async function sessionDone(): Promise<RevisionSettings> {
  const { data, response, error } = await api.POST("/api/v1/revision/done");
  if (data === undefined) throw new ApiError(response.status, error);
  return data;
}
