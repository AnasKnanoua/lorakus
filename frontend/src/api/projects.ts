/**
 * Idées, projets et tâches de projet (PR 51, module projects). Chaque tâche de projet a sa
 * tâche dans le planning : la terminer ici la termine aussi, et la terminer dans le chat la
 * termine ici. Les jours sans activité et les retards viennent du serveur.
 */
import { ApiError, ModuleDisabledError, RefusedError, api, type Schemas } from "./client";

export type Idea = Schemas["IdeaOut"];
export type Project = Schemas["ProjectOut"];
export type ProjectTask = Schemas["ProjectTaskOut"];
export type ProgressPoint = Schemas["ProgressOut"];

/** Le module projects n'est pas activé pour cet utilisateur (l'API répond 404). */
export class ProjectsDisabledError extends ModuleDisabledError {
  constructor() {
    super("projects");
    this.name = "ProjectsDisabledError";
  }
}

/** Refus lisible renvoyé par le serveur (doublon, limite, date invraisemblable...). */
export class ProjectsRefusedError extends RefusedError {
  constructor(message: string) {
    super(message);
    this.name = "ProjectsRefusedError";
  }
}

function failure(status: number, error: unknown): Error {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (status === 422) {
    return new ProjectsRefusedError(typeof detail === "string" ? detail : "Saisie refusée : vérifie les champs.");
  }
  return new ApiError(status, error);
}

export async function listIdeas(state: "inbox" | "archived" = "inbox"): Promise<Idea[]> {
  const { data, response, error } = await api.GET("/api/v1/projects/ideas", { params: { query: { state } } });
  if (response.status === 404) throw new ProjectsDisabledError();
  if (data === undefined) throw new ApiError(response.status, error);
  return data;
}

export async function addIdea(text: string): Promise<Idea> {
  const { data, response, error } = await api.POST("/api/v1/projects/ideas", { body: { text } });
  if (data === undefined) throw failure(response.status, error);
  return data;
}

export async function updateIdea(id: string, text: string): Promise<void> {
  const { response, error } = await api.PUT("/api/v1/projects/ideas/{idea_id}", {
    params: { path: { idea_id: id } },
    body: { text },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function archiveIdea(id: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/ideas/{idea_id}/archive", {
    params: { path: { idea_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function removeIdea(id: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/projects/ideas/{idea_id}", {
    params: { path: { idea_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function listProjects(state: "active" | "done" = "active"): Promise<Project[]> {
  const { data, response, error } = await api.GET("/api/v1/projects/projects", { params: { query: { state } } });
  if (response.status === 404) throw new ProjectsDisabledError();
  if (data === undefined) throw new ApiError(response.status, error);
  return data;
}

export async function addProject(draft: {
  name: string;
  description?: string | null;
  idea_id?: string | null;
}): Promise<Project> {
  const { data, response, error } = await api.POST("/api/v1/projects/projects", { body: draft });
  if (data === undefined) throw failure(response.status, error);
  return data;
}

export async function finishProject(id: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/projects/{project_id}/finish", {
    params: { path: { project_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

/** Le nom et la description tels qu'ils doivent être ; `null` retire la description. */
export async function updateProject(id: string, draft: Schemas["ProjectEdit"]): Promise<void> {
  const { response, error } = await api.PUT("/api/v1/projects/projects/{project_id}", {
    params: { path: { project_id: id } },
    body: draft,
  });
  if (!response.ok) throw failure(response.status, error);
}

/** Remet un projet en cours, avec les étapes que sa fin avait terminées (D-AH). */
export async function reopenProject(id: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/projects/{project_id}/reopen", {
    params: { path: { project_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function removeProject(id: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/projects/projects/{project_id}", {
    params: { path: { project_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

export type StepDraft = Schemas["TaskEdit"];

export async function addProjectTask(
  projectId: string,
  draft: StepDraft,
): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/projects/{project_id}/tasks", {
    params: { path: { project_id: projectId } },
    body: draft,
  });
  if (!response.ok) throw failure(response.status, error);
}

/** Termine une tâche de projet ; `actualMinutes` : le temps réellement passé, s'il est donné. */
export async function completeProjectTask(id: string, actualMinutes: number | null = null): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/tasks/{task_id}/complete", {
    params: { path: { task_id: id } },
    body: actualMinutes === null ? null : { actual_minutes: actualMinutes },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function reopenProjectTask(id: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/tasks/{task_id}/reopen", {
    params: { path: { task_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function updateProjectTask(id: string, draft: StepDraft): Promise<void> {
  const { response, error } = await api.PUT("/api/v1/projects/tasks/{task_id}", {
    params: { path: { task_id: id } },
    body: draft,
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function removeProjectTask(id: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/projects/tasks/{task_id}", {
    params: { path: { task_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

/** Un point d'avancement (D-AG) : un court texte, daté par le serveur. */
export async function addProgress(projectId: string, text: string): Promise<void> {
  const { response, error } = await api.POST("/api/v1/projects/projects/{project_id}/progress", {
    params: { path: { project_id: projectId } },
    body: { text },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function removeProgress(id: string): Promise<void> {
  const { response, error } = await api.DELETE("/api/v1/projects/progress/{progress_id}", {
    params: { path: { progress_id: id } },
  });
  if (!response.ok) throw failure(response.status, error);
}

export async function enableProjects(): Promise<void> {
  const { response, error } = await api.PUT("/api/v1/modules/{module_id}", {
    params: { path: { module_id: "projects" } },
    body: { enabled: true },
  });
  if (!response.ok) throw new ApiError(response.status, error);
}
