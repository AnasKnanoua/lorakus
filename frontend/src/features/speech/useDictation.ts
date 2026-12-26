import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { DictationRefusedError, getSpeechStatus, transcribe } from "@/api/speech";

/** Formats essayés dans l'ordre : Opus (Chrome, Firefox), puis AAC (Safari). */
const PREFERRED_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
const FALLBACK_MAX_SECONDS = 120;

type Phase = { kind: "idle" } | { kind: "recording"; seconds: number } | { kind: "transcribing" };

/** Le navigateur sait-il enregistrer le micro ? (absent : pas de bouton, jamais d'erreur). */
export function canRecord(): boolean {
  // mediaDevices est absent hors HTTPS, même si les types le disent toujours présent.
  const devices = (navigator as { mediaDevices?: MediaDevices }).mediaDevices;
  return typeof MediaRecorder !== "undefined" && typeof devices?.getUserMedia === "function";
}

function recorderType(): string | undefined {
  return PREFERRED_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
}

function micMessage(failure: unknown): string {
  const name = failure instanceof DOMException ? failure.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "Lorakus n'a pas accès au micro. Autorise-le dans les réglages du navigateur.";
  }
  if (name === "NotFoundError") {
    return "Aucun micro trouvé sur cet appareil.";
  }
  return "Le micro n'a pas pu démarrer. Réessaie.";
}

export interface Dictation {
  /** Le navigateur sait enregistrer et le serveur transcrire ; sinon, aucun bouton. */
  available: boolean;
  phase: Phase;
  /** Un enregistrement ou une transcription est en cours. */
  active: boolean;
  toggle: () => void;
}

/**
 * La dictée (PR 63) : un appui enregistre, un second arrête ; l'enregistrement est envoyé à
 * /api/v1/speech/transcriptions et le texte reçu est rendu par `onText`, pour que la personne le
 * relise avant d'envoyer. Rien ne part sans un appui ; deux minutes au plus, puis arrêt seul.
 */
export function useDictation({
  onText,
  onError,
}: {
  onText: (text: string) => void;
  onError: (message: string | null) => void;
}): Dictation {
  const supported = canRecord();
  const status = useQuery({ queryKey: ["speech"], queryFn: getSpeechStatus, enabled: supported, staleTime: 5 * 60_000 });
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const discard = useRef(false);
  const elapsed = useRef(0);
  const maxSeconds = status.data?.maxSeconds ?? FALLBACK_MAX_SECONDS;

  const release = useCallback(() => {
    if (timer.current !== null) {
      clearInterval(timer.current);
      timer.current = null;
    }
    stream.current?.getTracks().forEach((track) => {
      track.stop();
    });
    stream.current = null;
  }, []);

  const stop = useCallback(() => {
    if (recorder.current?.state === "recording") {
      recorder.current.stop();
    }
  }, []);

  // En quittant la page pendant un enregistrement : micro coupé, rien n'est envoyé.
  useEffect(
    () => () => {
      discard.current = true;
      stop();
      release();
    },
    [stop, release],
  );

  async function send(audio: Blob) {
    setPhase({ kind: "transcribing" });
    try {
      onText(await transcribe(audio));
    } catch (failure) {
      onError(
        failure instanceof DictationRefusedError ? failure.message : "La dictée n'a pas abouti. Réessaie.",
      );
    } finally {
      setPhase({ kind: "idle" });
    }
  }

  async function start() {
    onError(null);
    let media: MediaStream;
    try {
      media = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (failure) {
      onError(micMessage(failure));
      return;
    }
    const type = recorderType();
    const rec = type === undefined ? new MediaRecorder(media) : new MediaRecorder(media, { mimeType: type });
    const chunks: Blob[] = [];
    rec.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    rec.onstop = () => {
      release();
      recorder.current = null;
      if (discard.current) return;
      void send(new Blob(chunks, { type: rec.mimeType || type || "audio/webm" }));
    };
    stream.current = media;
    recorder.current = rec;
    discard.current = false;
    rec.start();
    elapsed.current = 0;
    setPhase({ kind: "recording", seconds: 0 });
    timer.current = setInterval(() => {
      elapsed.current += 1;
      setPhase({ kind: "recording", seconds: elapsed.current });
      if (elapsed.current >= maxSeconds) stop(); // deux minutes : arrêt et envoi
    }, 1000);
  }

  return {
    available: supported && status.data?.available === true,
    phase,
    active: phase.kind !== "idle",
    toggle: () => {
      if (phase.kind === "recording") stop();
      else void start();
    },
  };
}
