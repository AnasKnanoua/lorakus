/**
 * Pages « Projets », « Idées » et d'un projet (PR 51, D-AC), contre le faux backend : activation,
 * idées (noter, archiver, supprimer, en faire un projet), projets (création, refus lisibles, étapes,
 * avancement, inactivité, fin, suppression), navigation, accessibilité.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import { emptyToday, installFakeApi, type FakeIdea, type FakeProject } from "@/test/fakeApi";
import { renderApp } from "@/test/renderApp";

type FakeTask = FakeProject["tasks"][number];

function idea(overrides: Partial<FakeIdea> = {}): FakeIdea {
  return { id: "i1", text: "Une appli pour suivre mes parties d'échecs", status: "inbox", created_at: "2026-11-17T10:00:00Z", ...overrides };
}

function task(overrides: Partial<FakeTask> = {}): FakeTask {
  return {
    id: "t1",
    title: "Écrire le README",
    status: "open",
    due_on: null,
    overdue: false,
    estimate_minutes: null,
    completed_at: null,
    ...overrides,
  };
}

function project(overrides: Partial<FakeProject> = {}): FakeProject {
  const tasks = overrides.tasks ?? [];
  return {
    id: "p1",
    name: "Portfolio",
    description: "Montrer mes projets",
    status: "active",
    open_tasks: tasks.filter((t) => t.status === "open").length,
    done_tasks: tasks.filter((t) => t.status === "done").length,
    idle_days: null,
    last_activity_at: "2026-11-17T10:00:00Z",
    finished_at: null,
    tasks,
    progress: [],
    ...overrides,
  };
}

/** Le texte de chaque ligne, espaces réduits. */
const texts = (list: HTMLElement) =>
  within(list)
    .getAllByRole("listitem", { hidden: true })
    .map((li) => li.textContent.replace(/\s+/g, " ").trim());

const DONE = task({ id: "t0", title: "Choisir le thème", status: "done", completed_at: "2026-11-01T09:00:00Z" });

describe("idées", () => {
  it("propose d'activer le module, puis note une idée avec le bouton de la page", async () => {
    const state = installFakeApi({ loggedIn: true, projectsEnabled: false });
    renderApp("/idees");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Activer" }));
    expect(state.projectsEnabled).toBe(true);
    expect(await screen.findByText(/^Aucune idée/)).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Idée" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Noter une idée" }));
    expect(sheet.queryByRole("group", { name: "Quoi noter" })).toBeNull(); // la page le dit déjà
    await user.type(sheet.getByLabelText("Quelle idée ?"), "Apprendre Rust");
    await user.click(sheet.getByRole("button", { name: "Noter" }));

    expect(texts(await screen.findByRole("list", { name: "Idées" }))).toEqual(["Apprendre Rust"]);
  });

  it("archive une idée, et la garde repliée", async () => {
    const state = installFakeApi({ loggedIn: true, ideas: [idea()] });
    renderApp("/idees");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: idea().text }));
    await user.click(await screen.findByRole("button", { name: "Archiver" }));

    expect(await screen.findByText(/^Aucune idée/)).toBeVisible();
    expect(state.ideas[0]?.status).toBe("archived");
    await user.click(await screen.findByText("Archivées"));
    expect(texts(screen.getByRole("list", { name: "Archivées" }))).toEqual([idea().text]);
  });

  it("ne supprime une idée qu'après confirmation", async () => {
    const state = installFakeApi({ loggedIn: true, ideas: [idea()] });
    renderApp("/idees");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: idea().text }));
    await user.click(await screen.findByRole("button", { name: "Supprimer" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Supprimer cette idée ?" });
    expect(dialog).toHaveTextContent("archive-la");
    expect(state.ideas).toHaveLength(1); // rien avant la confirmation
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));

    expect(await screen.findByText(/^Aucune idée/)).toBeVisible();
    expect(state.ideas).toEqual([]);
  });

  it("corrige une idée ; refusée, elle dit pourquoi et garde le texte", async () => {
    const state = installFakeApi({ loggedIn: true, ideas: [idea(), idea({ id: "i2", text: "Apprendre Rust" })] });
    renderApp("/idees");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: idea().text }));
    await user.click(await screen.findByRole("button", { name: "Modifier" }));
    const field = await screen.findByLabelText<HTMLTextAreaElement>("Ton idée");
    expect(field).toHaveValue(idea().text);
    expect(field).toHaveFocus();
    expect(field.selectionStart).toBe(idea().text.length); // on reprend à la fin
    await user.clear(field);
    await user.type(field, "apprendre rust");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cette idée est déjà dans ta boîte.");
    expect(field).toHaveValue("apprendre rust");

    await user.type(field, " en 2027 ");
    expect(screen.queryByRole("alert")).toBeNull();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("button", { name: "apprendre rust en 2027" })).toBeVisible();
    expect(state.requests.filter((r) => r.method === "PUT").at(-1)?.body).toEqual({ text: "apprendre rust en 2027" });
  });

  it("fait d'une idée un projet et ouvre sa page : l'idée devient sa description", async () => {
    const state = installFakeApi({ loggedIn: true, ideas: [idea()] });
    const { router } = renderApp("/idees");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: idea().text }));
    await user.click(await screen.findByRole("button", { name: "En faire un projet" }));
    const form = within(await screen.findByRole("form", { name: "En faire un projet" }));
    const name = form.getByLabelText("Nom du projet");
    expect(name).toHaveValue(idea().text); // assez courte pour être déjà un nom
    await user.clear(name);
    await user.type(name, "Échecs");
    await user.click(form.getByRole("button", { name: "Créer le projet" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Échecs" })).toBeVisible();
    expect(screen.getByText(idea().text)).toBeVisible();
    expect(router.state.location.pathname).toBe(`/projets/${state.projects[0]?.id ?? ""}`);
    expect(state.ideas).toEqual([]);
    expect(state.requests.find((r) => r.path === "/api/v1/projects/projects" && r.method === "POST")?.body).toEqual({
      name: "Échecs",
      description: null,
      idea_id: "i1",
    });
  });

  it("une idée trop longue pour un nom laisse le champ vide", async () => {
    installFakeApi({ loggedIn: true, ideas: [idea({ text: "Une idée ".repeat(12).trim() })] });
    renderApp("/idees");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Une idée/ }));
    await user.click(await screen.findByRole("button", { name: "En faire un projet" }));
    expect(await screen.findByLabelText("Nom du projet")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Créer le projet" })).toBeDisabled();
  });
});

describe("la liste des projets", () => {
  it("crée un projet avec le bouton de la page, et refuse un nom déjà pris", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project()] });
    renderApp("/projets");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Projet" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Noter un projet" }));
    const name = sheet.getByLabelText("Quel projet ?");
    await user.type(name, "portfolio");
    await user.click(sheet.getByRole("button", { name: "Noter" }));
    expect(await sheet.findByRole("alert")).toHaveTextContent("Tu as déjà un projet de ce nom.");

    await user.clear(name);
    await user.type(name, "Lorakus");
    await user.type(sheet.getByLabelText("En une phrase, facultatif"), "Mon assistant");
    await user.click(sheet.getByRole("button", { name: "Noter" }));

    await user.click(await screen.findByRole("link", { name: "Lorakus Aucune étape" }));
    expect(await screen.findByText("Mon assistant")).toBeVisible();
    expect(state.projects.map((p) => p.name)).toEqual(["Portfolio", "Lorakus"]);
  });

  it("dit la prochaine étape, l'avancement ou le retard, et met à part ce qui dort", async () => {
    installFakeApi({
      loggedIn: true,
      projects: [
        project({
          tasks: [DONE, task({ title: "Sans date" }), task({ id: "t2", title: "Mettre en ligne", due_on: "2026-11-20" })],
        }),
        project({ id: "p2", name: "Site", tasks: [task({ id: "t3", due_on: "2026-11-15", overdue: true })] }),
        project({ id: "p3", name: "Vidéo", idle_days: 16, tasks: [DONE] }),
      ],
    });
    renderApp("/projets");

    expect(texts(await screen.findByRole("list", { name: "En cours" }))).toEqual([
      "Portfolio Mettre en ligne 1 sur 3", // la date la plus proche d'abord
      "Site Écrire le README en retard",
    ]);
    expect(screen.getByText("en retard")).toHaveClass("text-danger");
    expect(texts(screen.getByRole("list", { name: "En pause" }))).toEqual(["Vidéo Tout est fait 1 sur 1"]);
  });

  it("s'ouvre depuis la barre latérale", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/");
    await userEvent.setup().click(await screen.findByRole("link", { name: "Projets" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Projets" })).toBeVisible();
    expect(await screen.findByText("Aucun projet en cours.")).toBeVisible();
  });
});

describe("un projet", () => {
  it("sépare la prochaine étape, la suite et ce qui est fait", async () => {
    installFakeApi({
      loggedIn: true,
      today: emptyToday(),
      projects: [
        project({
          idle_days: 16,
          tasks: [
            DONE,
            task({ id: "t4", title: "Demander un avis" }),
            task({ id: "t2", title: "Mettre en ligne", due_on: "2026-11-20", estimate_minutes: 60 }),
            task({ due_on: "2026-11-15", overdue: true, estimate_minutes: 90 }),
          ],
        }),
      ],
    });
    renderApp("/projets/p1");

    expect(await screen.findByText("En pause : rien depuis 16 jours.")).toBeVisible();
    await screen.findByText("dimanche"); // le jour du serveur est lu à part
    expect(texts(screen.getByRole("list", { name: "Prochaine étape" }))).toEqual([
      "Écrire le README 1 h 30 · en retard dimanche",
    ]);
    expect(texts(screen.getByRole("list", { name: "Ensuite" }))).toEqual([
      "Mettre en ligne 1 h vendredi",
      "Demander un avis",
    ]);
    expect(texts(screen.getByRole("list", { name: "Terminé", hidden: true }))).toEqual(["Choisir le thème"]);
    expect(screen.getByRole("link", { name: "Retour à Projets" })).toHaveAttribute("href", "/projets");
  });

  it("coupe une longue description, et la donne en entier sur demande", async () => {
    installFakeApi({ loggedIn: true, projects: [project({ description: "Une phrase. ".repeat(20).trim() })] });
    renderApp("/projets/p1");
    const text = await screen.findByText(/^Une phrase/);
    expect(text).toHaveClass("line-clamp-3");
    await userEvent.setup().click(screen.getByRole("button", { name: "Tout lire" }));
    expect(text).not.toHaveClass("line-clamp-3");
  });

  it("ajoute plusieurs étapes à la suite, avec date et durée ou sans rien de plus", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project()], today: emptyToday() });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Ajouter une étape" }));
    const form = within(await screen.findByRole("form", { name: "Ajouter une étape" }));
    const field = form.getByLabelText("Quelle étape ?");
    expect(field).toHaveFocus();
    await user.type(field, "Écrire le README");
    await user.click(form.getByRole("button", { name: "Pour Sans date" }));
    await user.click(await screen.findByRole("button", { name: "Demain" }));
    // Une date facultative se retire comme elle s'est mise.
    await user.click(await form.findByRole("button", { name: /^Pour jeudi 19 novembre/ }));
    await user.click(await screen.findByRole("button", { name: "Sans date" }));
    await user.click(await form.findByRole("button", { name: "Pour Sans date" }));
    await user.click(await screen.findByRole("button", { name: /^mercredi 25 novembre/ }));
    await user.click(form.getByRole("button", { name: "2 h" }));
    await user.click(form.getByRole("button", { name: "Ajouter" }));

    expect(await form.findByText("« Écrire le README » est ajoutée. Une autre ?")).toBeVisible();
    expect(field).toHaveValue("");
    expect(field).toHaveFocus();
    await user.type(field, "Acheter le domaine");
    await user.click(form.getByRole("button", { name: "Ajouter" }));
    await waitFor(() => {
      expect(state.projects[0]?.tasks).toHaveLength(2);
    });

    const sent = state.requests.filter((r) => r.path.endsWith("/tasks") && r.method === "POST").map((r) => r.body);
    expect(sent).toEqual([
      { title: "Écrire le README", due_on: "2026-11-25", estimate_minutes: 120 },
      { title: "Acheter le domaine", due_on: null, estimate_minutes: null },
    ]);
  });

  it("termine une étape après la question, avec le temps passé s'il est donné", async () => {
    const state = installFakeApi({
      loggedIn: true,
      projects: [project({ tasks: [task(), task({ id: "t2", title: "Mettre en ligne" })] })],
    });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Terminer Écrire le README" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Terminer « Écrire le README » ?" }));
    expect(state.projects[0]?.tasks[0]?.status).toBe("open"); // rien avant la réponse
    await user.click(dialog.getByRole("button", { name: "2 h" }));
    await user.click(dialog.getByRole("button", { name: "Terminer" }));
    expect(texts(await screen.findByRole("list", { name: "Terminé", hidden: true }))).toEqual(["Écrire le README"]);

    await user.click(await screen.findByRole("button", { name: "Terminer Mettre en ligne" }));
    await user.click(await screen.findByRole("button", { name: "Terminer" }));
    await waitFor(() => {
      expect(screen.queryByRole("list", { name: "Prochaine étape" })).toBeNull();
    });
    expect(state.requests.filter((r) => r.path.endsWith("/complete")).map((r) => r.body)).toEqual([
      { actual_minutes: 120 },
      null, // aucun temps inventé
    ]);
  });

  it("supprime une étape après confirmation", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project({ tasks: [task({ estimate_minutes: 60 })] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /^Écrire le README/ }));
    await user.click(await screen.findByRole("button", { name: "Supprimer" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Supprimer « Écrire le README » ?" });
    expect(dialog).toHaveTextContent("Elle disparaît aussi de ta journée.");
    expect(state.projects[0]?.tasks).toHaveLength(1);
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));

    await waitFor(() => {
      expect(screen.queryByText("Écrire le README")).toBeNull();
    });
    expect(state.projects[0]?.tasks).toEqual([]);
  });

  it("« Annuler » remet à faire l'étape terminée à l'instant", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project({ tasks: [task()] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Terminer Écrire le README" }));
    await user.click(await screen.findByRole("button", { name: "Terminer" }));
    expect(await screen.findByText("Terminé : Écrire le README")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Annuler" }));
    expect(await screen.findByRole("button", { name: "Terminer Écrire le README" })).toBeVisible();
    expect(state.requests.filter((r) => r.path.endsWith("/reopen")).map((r) => r.path)).toEqual([
      "/api/v1/projects/tasks/t1/reopen",
    ]);
  });

  it("rouvre une étape terminée ; refusée, elle dit pourquoi", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project({ tasks: [{ ...DONE }, task({ title: DONE.title })] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();
    await user.click(await screen.findByText("Terminé"));
    await user.click(within(screen.getByRole("list", { name: "Terminé" })).getByRole("button", { name: DONE.title }));
    const sheet = within(await screen.findByRole("dialog", { name: DONE.title }));
    expect(sheet.getByText("Terminé dimanche 1 novembre.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Remettre à faire" }));
    expect(await sheet.findByRole("alert")).toHaveTextContent("Cette tâche est déjà ouverte dans ce projet.");

    state.projects[0]?.tasks.pop();
    await user.click(sheet.getByRole("button", { name: "Remettre à faire" }));
    expect(await screen.findByText("C'est de nouveau à faire.")).toBeVisible();
    await waitFor(() => {
      expect(state.projects[0]?.tasks.map((t) => t.status)).toEqual(["open"]);
    });
  });

  it("corrige une étape : titre, date et durée, sans perdre une durée hors de la liste", async () => {
    const late = task({ due_on: "2026-11-10", overdue: true, estimate_minutes: 90 });
    const state = installFakeApi({ loggedIn: true, today: emptyToday(), projects: [project({ tasks: [late] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();
    const edit = async (name: RegExp) => {
      await user.click(await screen.findByRole("button", { name }));
      await user.click(await screen.findByRole("button", { name: "Modifier" }));
      return within(await screen.findByRole("form", { name: /^Modifier/ }));
    };
    let form = await edit(/^Écrire le README/);
    expect(form.getByRole("button", { name: "1 h 30" })).toHaveAttribute("aria-pressed", "true");
    const title = form.getByLabelText("Quelle étape ?");
    await user.clear(title);
    expect(form.getByRole("button", { name: "Enregistrer" })).toBeDisabled();
    await user.type(title, "Relire le README");
    await user.click(form.getByRole("button", { name: "Enregistrer" }));

    // Rien d'autre n'a bougé.
    form = await edit(/^Relire le README/);
    const puts = () => state.requests.filter((r) => r.method === "PUT").map((r) => [r.path, r.body]);
    expect(puts()).toEqual([
      ["/api/v1/projects/tasks/t1", { title: "Relire le README", due_on: "2026-11-10", estimate_minutes: 90 }],
    ]);
    // Une date passée reste possible, comme pour un devoir ; date et durée se retirent.
    await user.click(form.getByRole("button", { name: /^Pour mardi 10 novembre/ }));
    await user.click(await screen.findByRole("button", { name: /^lundi 9 novembre/ }));
    await user.click(await form.findByRole("button", { name: /^Pour lundi 9 novembre/ }));
    await user.click(await screen.findByRole("button", { name: "Sans date" }));
    await user.click(form.getByRole("button", { name: "1 h 30" }));
    await user.click(form.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(puts()[1]?.[1]).toEqual({ title: "Relire le README", due_on: null, estimate_minutes: null });
    });
  });

  it("une correction refusée dit pourquoi, et garde ce qui est écrit", async () => {
    installFakeApi({ loggedIn: true, projects: [project({ tasks: [task(), task({ id: "t2", title: "Suite" })] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Suite/ }));
    await user.click(await screen.findByRole("button", { name: "Modifier" }));
    const field = await screen.findByLabelText("Quelle étape ?");
    await user.clear(field);
    await user.type(field, "écrire le readme{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Cette tâche est déjà ouverte dans ce projet.");
    expect(field).toHaveValue("écrire le readme");
  });

  it("corrige le nom et la description du projet, et dit un nom déjà pris", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project(), project({ id: "p2", name: "Site" })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Modifier le projet" }));
    const form = within(await screen.findByRole("form", { name: "Modifier « Portfolio »" }));
    const name = form.getByLabelText("Nom");
    expect(form.getByLabelText("Description, facultative")).toHaveValue("Montrer mes projets");
    await user.clear(name);
    await user.type(name, "site");
    await user.click(form.getByRole("button", { name: "Enregistrer" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Tu as déjà un projet de ce nom.");
    expect(name).toHaveValue("site");

    await user.type(name, " perso");
    await user.clear(form.getByLabelText("Description, facultative"));
    await user.type(form.getByLabelText("Description, facultative"), "{Enter}"); // Entrée enregistre
    expect(await screen.findByRole("heading", { level: 1, name: "site perso" })).toBeVisible();
    expect(state.requests.filter((r) => r.method === "PUT").at(-1)?.body).toEqual({ name: "site perso", description: null });
  });

  it.each([
    [[DONE], "Terminé : Portfolio"],
    [[DONE, task()], "Terminé avec sa dernière étape : Portfolio"],
    [[DONE, task(), task({ id: "t2", title: "Suite" })], "Terminé avec ses 2 étapes : Portfolio"],
  ])("termine le projet, le dit, et « Annuler » rend ce qui s'est terminé avec lui (%#)", async (tasks, said) => {
    const before = tasks.map((t) => t.status);
    const state = installFakeApi({ loggedIn: true, projects: [project({ tasks: tasks.map((t) => ({ ...t })) })] });
    const { router } = renderApp("/projets/p1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Terminer le projet" }));

    expect(await screen.findByText(said)).toBeVisible();
    expect(router.state.location.pathname).toBe("/projets");
    expect(await screen.findByText("Aucun projet en cours.")).toBeVisible();
    await user.click(await screen.findByText("Terminés"));
    expect(texts(screen.getByRole("list", { name: "Terminés" }))).toEqual(["Portfolio terminé le 18 nov."]);

    await user.click(screen.getByRole("button", { name: "Annuler" }));
    expect(await screen.findByText("Le projet est de nouveau en cours.")).toBeVisible();
    expect(await screen.findByRole("link", { name: /^Portfolio/ })).toBeVisible();
    expect(state.projects[0]?.tasks.map((t) => t.status)).toEqual(before);
  });

  it("dit pourquoi un projet ne se termine pas, et reste sur sa page", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project()] });
    const { router } = renderApp("/projets/p1");
    const user = userEvent.setup();
    const end = await screen.findByRole("button", { name: "Terminer le projet" });
    state.projects = []; // supprimé ailleurs
    await user.click(end);
    expect(await screen.findByRole("alert")).toHaveTextContent("Projet introuvable.");
    expect(router.state.location.pathname).toBe("/projets/p1");
  });

  it.each([
    [[DONE], "Ses étapes restent terminées."],
    [[DONE, task({ status: "done", completed_at: "2026-11-15T12:00:00Z" })], "L'étape terminée avec lui redevient à faire."],
  ])("remet en cours un projet terminé, et dit ce qui rouvre (%#)", async (tasks, said) => {
    const ended = project({ status: "done", finished_at: "2026-11-15T12:00:00Z", tasks });
    installFakeApi({ loggedIn: true, projects: [ended] });
    renderApp("/projets");
    const user = userEvent.setup();
    await user.click(await screen.findByText("Terminés"));
    await user.click(screen.getByRole("button", { name: /^Portfolio/ }));
    const sheet = within(await screen.findByRole("dialog", { name: "Portfolio" }));
    expect(sheet.getByText("Terminé dimanche 15 novembre.")).toBeVisible();
    expect(sheet.getByText(said)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Remettre en cours" }));
    expect(await screen.findByRole("link", { name: /^Portfolio/ })).toBeVisible();
    expect(screen.queryByText("Terminés")).toBeNull();
  });

  it("ne supprime un projet qu'après confirmation, étapes comprises", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project({ tasks: [task()] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Supprimer le projet" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Supprimer « Portfolio » ?" });
    expect(dialog).toHaveTextContent("Ses étapes sont supprimées aussi");
    expect(state.projects).toHaveLength(1);
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));

    expect(await screen.findByText("Aucun projet en cours.")).toBeVisible();
    expect(state.projects).toEqual([]);
  });

  it("dit qu'un projet n'est plus là", async () => {
    installFakeApi({ loggedIn: true });
    renderApp("/projets/inconnu");
    expect(await screen.findByText("Ce projet est terminé, ou n'existe plus.")).toBeVisible();
  });
});

describe("où j'en suis", () => {
  const point = (id: string, text: string, created_at: string) => ({ id, text, created_at });
  const LAST = point("n3", "La connexion marche, il reste le paiement.", "2026-11-17T10:00:00Z");
  const BEFORE = point("n2", "Le logo est choisi.", "2026-11-13T10:00:00Z");
  const FIRST = point("n1", "Je commence.", "2026-10-02T10:00:00Z");
  const titles = () => screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
  const say = () => screen.findByRole("button", { name: "Dire où j'en suis" });

  afterEach(() => {
    Reflect.deleteProperty(navigator, "mediaDevices");
  });

  it("montre le dernier point et sa date sous la prochaine étape, les autres repliés en bas", async () => {
    installFakeApi({
      loggedIn: true,
      today: emptyToday(),
      projects: [project({ tasks: [task(), task({ id: "t2", title: "Suite" })], progress: [LAST, BEFORE, FIRST] })],
    });
    renderApp("/projets/p1");

    const block = await screen.findByRole("list", { name: "Où j'en suis" });
    await waitFor(() => {
      expect(texts(block)).toEqual([`${LAST.text} Hier`, "Dire où j'en suis"]);
    });
    expect(titles()).toEqual(["Prochaine étape", "Où j'en suis", "Ensuite"]);
    const past = screen.getByRole("list", { name: "Où j'en étais", hidden: true });
    expect(past).not.toBeVisible();
    await userEvent.setup().click(screen.getByText("Où j'en étais"));
    expect(past).toBeVisible();
    expect(texts(past)).toEqual([`${BEFORE.text} Vendredi`, `${FIRST.text} 2 oct.`]);
  });

  it("date un point dans le fuseau du compte, pas dans celui de l'appareil", async () => {
    installFakeApi({
      loggedIn: true,
      today: { ...emptyToday(), timezone: "Asia/Tokyo" },
      projects: [project({ progress: [point("n1", "Tard le soir.", "2026-11-17T16:00:00Z")] })],
    });
    renderApp("/projets/p1");
    expect(await screen.findByRole("button", { name: "Tard le soir. Aujourd'hui" })).toBeVisible();
  });

  it("tient en une ligne tant que rien n'est noté", async () => {
    installFakeApi({ loggedIn: true, projects: [project({ tasks: [task()] })] });
    renderApp("/projets/p1");
    expect(await say()).toBeVisible();
    expect(titles()).toEqual(["Prochaine étape"]);
    expect(screen.queryByText("Où j'en étais")).toBeNull();
  });

  it("note un point écrit, et l'affiche", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project({ progress: [BEFORE] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await say());
    const field = await screen.findByLabelText("Où en es-tu ?");
    expect(field).toHaveFocus();
    expect(screen.getByRole("button", { name: "Noter" })).toBeDisabled();
    await user.type(field, "  La galerie est en ligne. ");
    await user.click(screen.getByRole("button", { name: "Noter" }));

    await waitFor(() => {
      expect(texts(screen.getByRole("list", { name: "Où j'en suis" }))[0]).toMatch(/^La galerie est en ligne\./);
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(state.requests.filter((r) => r.path.endsWith("/progress")).map((r) => r.body)).toEqual([
      { text: "La galerie est en ligne." },
    ]);
    // Le suivant part d'un champ vide.
    await user.click(await say());
    expect(await screen.findByLabelText("Où en es-tu ?")).toHaveValue("");
  });

  it("dit pourquoi un point est refusé, et garde le texte, feuille fermée comprise", async () => {
    installFakeApi({ loggedIn: true, projects: [project({ progress: [LAST] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();
    await user.click(await say());
    await user.type(await screen.findByLabelText("Où en es-tu ?"), `${LAST.text}{Enter}`);
    expect(await screen.findByRole("alert")).toHaveTextContent("C'est déjà noté pour ce projet.");
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await user.click(await say());
    expect(await screen.findByLabelText("Où en es-tu ?")).toHaveValue(LAST.text);
  });

  it("dicte un point ; trop long, il attend d'être raccourci", async () => {
    class Recorder {
      static isTypeSupported = () => true;
      state = "inactive";
      mimeType = "audio/webm";
      ondataavailable: ((event: { data: Blob }) => void) | null = null;
      onstop: (() => void) | null = null;
      start() {
        this.state = "recording";
      }
      stop() {
        this.state = "inactive";
        this.ondataavailable?.({ data: new Blob([new Uint8Array(2000)]) });
        this.onstop?.();
      }
    }
    vi.stubGlobal("MediaRecorder", Recorder);
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: () => Promise.resolve({ getTracks: () => [] }) },
    });
    const state = installFakeApi({ loggedIn: true, projects: [project()], transcripts: ["b".repeat(498)] });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await say());
    await user.click(await screen.findByRole("button", { name: "Dicter" }));
    const stop = await screen.findByRole("button", { name: /Arrêter la dictée/ });
    // Écrit pendant qu'on parle : gardé.
    const field = screen.getByLabelText("Où en es-tu ?");
    await user.type(field, "Oui");
    await user.click(stop);
    await waitFor(() => {
      expect(field).toHaveValue(`Oui ${"b".repeat(498)}`);
    });
    expect(screen.getByText(/^2 caractères de trop\./)).toBeVisible();
    expect(screen.getByRole("button", { name: "Noter" })).toBeDisabled();
    await user.type(field, "{Enter}");
    expect(state.requests.filter((r) => r.path.endsWith("/progress"))).toEqual([]);

    await user.type(field, "{Backspace}{Backspace}");
    expect(screen.queryByText(/de trop/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Noter" }));
    await waitFor(() => {
      expect(state.projects[0]?.progress[0]?.text).toBe(`Oui ${"b".repeat(496)}`);
    });
  });

  it("supprime un point noté par erreur après confirmation ; le précédent redevient le dernier", async () => {
    const state = installFakeApi({ loggedIn: true, projects: [project({ progress: [LAST, BEFORE] })] });
    renderApp("/projets/p1");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: new RegExp(`^${LAST.text}`) }));
    const sheet = within(await screen.findByRole("dialog", { name: "Où j'en suis" }));
    expect(sheet.getByText("Noté mardi 17 novembre.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Supprimer" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Supprimer ce point ?" });
    expect(state.projects[0]?.progress).toHaveLength(2);
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));

    await waitFor(() => {
      expect(texts(screen.getByRole("list", { name: "Où j'en suis" }))[0]).toMatch(/^Le logo est choisi\./);
    });
    expect(screen.queryByText("Où j'en étais")).toBeNull();
    expect(state.projects[0]?.progress).toEqual([BEFORE]);
  });
});

describe("accessibilité", () => {
  const PROJECT = project({
    idle_days: 20,
    progress: [
      { id: "n2", text: "La connexion marche.", created_at: "2026-11-01T10:00:00Z" },
      { id: "n1", text: "Je commence.", created_at: "2026-10-02T10:00:00Z" },
    ],
    tasks: [DONE, task({ due_on: "2026-11-10", overdue: true }), task({ id: "t2", title: "Suite" })],
  });
  it.each([
    ["/projets", null],
    ["/projets/p1", "Dire où j'en suis"],
    ["/projets/p1", /^La connexion marche/],
    ["/projets/p1", "Ajouter une étape"],
    ["/projets/p1", /^Suite/],
    ["/projets/p1", "Modifier le projet"],
    ["/idees", idea().text],
  ])("%s, feuille %s : aucun défaut détectable", async (path, opens) => {
    installFakeApi({ loggedIn: true, ideas: [idea()], projects: [PROJECT] });
    renderApp(path);
    const user = userEvent.setup();
    await screen.findAllByRole("listitem");
    if (opens !== null) {
      await user.click(await screen.findByRole("button", { name: opens }));
      await screen.findByRole("dialog");
    }
    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => `${v.id} : ${v.help}`)).toEqual([]);
  });
});
