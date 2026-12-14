/**
 * Capture rapide (PR 62) : le texte du bouton « Noter une idée » va au Core, qui le confie au
 * module de capture (la boîte à idées de Projets aujourd'hui), comme un message au bot
 * Telegram. L'interface ne connaît aucun module : la dictée (PR 63) passera par ici.
 */
import { ApiError, api } from "./client";

/** Refus lisible : idée vide, trop longue, déjà notée, boîte pleine ou désactivée. */
export class CaptureRefusedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CaptureRefusedError";
  }
}

/** Range `text` ; renvoie la phrase de confirmation écrite par le module. */
export async function captureText(text: string): Promise<string> {
  const { data, response, error } = await api.POST("/api/v1/capture", { body: { text } });
  if (data !== undefined) {
    return data.message;
  }
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if ((response.status === 409 || response.status === 422) && typeof detail === "string") {
    throw new CaptureRefusedError(detail);
  }
  throw new ApiError(response.status, error);
}
