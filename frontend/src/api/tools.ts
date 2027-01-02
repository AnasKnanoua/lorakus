/**
 * Cartes de confirmation (PR 38) : une action proposee dans le chat n'a lieu qu'apres le clic
 * de l'utilisateur. Ces trois appels sont les seuls moyens de la confirmer ou de la refuser ;
 * le modele n'y a pas acces.
 */
import { api, ApiError, errorCode, type Schemas } from "./client";

/** Outil d'une reponse : indication (activity) ou carte de confirmation (card). */
export type ToolAction = Schemas["ActionOut"];
export type CardStatus = NonNullable<ToolAction["status"]>;

/** Issue d'un clic : fait, preuve d'identite a redonner, ou refus avec son explication. */
export type CardOutcome = { kind: "done" } | { kind: "reauth" } | { kind: "error"; message: string };

/** Une ligne de la liste, relue en base : son etat reel, et pourquoi ce n'est pas celui demande. */
export type CardDecision = Schemas["DecisionOut"];
export type DecideOutcome = { kind: "done"; lines: CardDecision[] } | { kind: "error"; message: string };

/** Un ajout dicte qui attend encore sa confirmation (D-AR), decrit maintenant par le serveur. */
export type WaitingLine = Schemas["WaitingLineOut"];
export type Waiting = Schemas["WaitingOut"];

export async function listWaiting(): Promise<Waiting> {
  const { data, response } = await api.GET("/api/v1/tools/confirmations");
  if (!data) throw new ApiError(response.status, "Liste indisponible");
  return data;
}

/** Une autre heure pour un rappel dont l'heure est passee : une carte neuve, toujours a confirmer. */
export async function retimeCard(confirmationId: string, day: string, hour: string): Promise<CardOutcome> {
  const { response, error } = await api.POST("/api/v1/tools/confirmations/{confirmation_id}/retime", {
    params: { path: { confirmation_id: confirmationId } },
    body: { day, hour },
  });
  return response.ok ? { kind: "done" } : { kind: "error", message: errorMessage(error) };
}

function errorMessage(body: unknown): string {
  if (typeof body === "object" && body !== null && "detail" in body && typeof body.detail === "string") {
    return body.detail;
  }
  return "L'action a échoué. Réessaie.";
}

export async function confirmCard(confirmationId: string): Promise<CardOutcome> {
  const { response, error } = await api.POST("/api/v1/tools/confirmations/{confirmation_id}", {
    params: { path: { confirmation_id: confirmationId } },
  });
  if (response.ok) {
    return { kind: "done" };
  }
  if (response.status === 403 && errorCode(error) === "reauth_required") {
    return { kind: "reauth" };
  }
  return { kind: "error", message: errorMessage(error) };
}

export async function cancelCard(confirmationId: string): Promise<CardOutcome> {
  const { response, error } = await api.POST("/api/v1/tools/confirmations/{confirmation_id}/cancel", {
    params: { path: { confirmation_id: confirmationId } },
  });
  return response.ok ? { kind: "done" } : { kind: "error", message: errorMessage(error) };
}

/**
 * Plusieurs changements d'un seul clic (PR 64c). Renvoyer la meme liste ne fait rien deux fois.
 * Une action sensible n'y passe jamais : le serveur la refuse, elle garde sa carte.
 */
export async function decideCards(confirm: string[], refuse: string[]): Promise<DecideOutcome> {
  const { data, error } = await api.POST("/api/v1/tools/confirmations/decide", { body: { confirm, refuse } });
  return data ? { kind: "done", lines: data } : { kind: "error", message: errorMessage(error) };
}
