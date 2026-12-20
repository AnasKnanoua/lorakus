/**
 * Dictée (PR 63, ADR 0045) : l'enregistrement du micro part au Core, qui le fait transcrire et
 * rend le texte. Rien n'est gardé côté serveur ; le texte revient dans le champ, où la
 * personne le relit avant de l'envoyer.
 */
import { ApiError, api } from "./client";

export interface SpeechStatus {
  available: boolean;
  maxSeconds: number;
}

/** Refus lisible : trop long, rien entendu, trop de dictées, transcription indisponible. */
export class DictationRefusedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "DictationRefusedError";
  }
}

export async function getSpeechStatus(): Promise<SpeechStatus> {
  const { data, response, error } = await api.GET("/api/v1/speech");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return { available: data.available, maxSeconds: data.max_seconds };
}

const READABLE = new Set([413, 415, 422, 429, 503]);

/** Texte prononcé dans `audio` (son type MIME est celui de l'enregistreur). */
export async function transcribe(audio: Blob): Promise<string> {
  const { data, response, error } = await api.POST("/api/v1/speech/transcriptions", {
    // Corps envoyé tel quel (audio brut), sans conversion en JSON.
    body: audio as unknown as string,
    bodySerializer: (body: unknown) => body as BodyInit,
    headers: { "Content-Type": audio.type || "audio/webm" },
  });
  if (data !== undefined) {
    return data.text;
  }
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (READABLE.has(response.status) && typeof detail === "string") {
    throw new DictationRefusedError(detail);
  }
  throw new ApiError(response.status, error);
}
