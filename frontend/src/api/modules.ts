/**
 * Modules installes et leur etat pour l'utilisateur (PR 59) : sert au bandeau qui avertit
 * quand un module indispensable est desactive, et a son bouton « Activer ».
 */
import { ApiError, api, type Schemas } from "./client";

export type ModuleState = Schemas["ModuleResponse"];

export async function listModules(): Promise<ModuleState[]> {
  const { data, response, error } = await api.GET("/api/v1/modules");
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}

export async function enableModule(moduleId: string): Promise<ModuleState> {
  const { data, response, error } = await api.PUT("/api/v1/modules/{module_id}", {
    params: { path: { module_id: moduleId } },
    body: { enabled: true },
  });
  if (data === undefined) {
    throw new ApiError(response.status, error);
  }
  return data;
}
