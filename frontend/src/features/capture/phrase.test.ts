/** La phrase d'un devoir : le jour et le cours lus par des règles, jamais devinés (D-AC). */
import { describe, expect, it } from "vitest";

import { readPhrase } from "./phrase";

const TODAY = "2026-11-18"; // un mercredi
const course = (name: string) => ({ id: name, name });
const COURSES = ["Réseaux", "Bases de données", "Statistiques", "Électronique", "CSEC507 Cryptographie", "SI"].map(course);
const read = (text: string, more: { exam?: boolean; corrected?: boolean; today?: string } = {}) =>
  readPhrase(text, { today: TODAY, courses: COURSES, ...more });

describe("le jour", () => {
  it.each([
    ["TP pour vendredi", "2026-11-20", "TP"],
    ["TP vendredi", "2026-11-20", "TP"],
    ["TP pour vendredi.", "2026-11-20", "TP"], // une dictée finit par un point
    ["Pour vendredi, finir le TP", "2026-11-20", "finir le TP"],
    ["Rendre pour vendredi le TP", "2026-11-20", "Rendre le TP"],
    ["TP à rendre pour le vendredi 20 novembre", "2026-11-20", "TP"],
    ["TP pour vendredi 20", "2026-11-20", "TP"],
    ["TP pour demain", "2026-11-19", "TP"],
    ["TP pour après-demain", "2026-11-20", "TP"],
    ["TP pour aujourd’hui", TODAY, "TP"],
    ["TP pour ce soir", TODAY, "TP"],
    ["TP pour mercredi", "2026-11-25", "TP"], // le prochain, jamais aujourd'hui
    ["TP dans 3 jours", "2026-11-21", "TP"],
    ["TP dans deux semaines", "2026-12-02", "TP"],
    ["TP pour dans une semaine", "2026-11-25", "TP"],
    ["TP pour le 3", "2026-12-03", "TP"],
    ["TP pour le 18", TODAY, "TP"],
    ["TP pour le 1er décembre", "2026-12-01", "TP"],
    ["TP 3 décembre", "2026-12-03", "TP"],
    ["TP pour le 3 déc.", "2026-12-03", "TP"],
    ["TP pour le 3/12", "2026-12-03", "TP"],
    ["TP pour le 03/01/2027", "2027-01-03", "TP"],
    ["TP pour vendredi en huit", "2026-11-27", "TP"],
    ["TP pour vendredi de la semaine prochaine", "2026-11-27", "TP"],
    ["TP pour lundi de la semaine prochaine", "2026-11-23", "TP"],
    ["TP pour lundi prochain", "2026-11-23", "TP"], // une seule lecture possible
    ["TP pour vendredi à 14 h", "2026-11-20", "TP pour vendredi à 14 h"], // l'heure n'est pas perdue
    ["TP jeudi 9 h", "2026-11-19", "TP jeudi 9 h"],
    ["TP pour jeudi matin", "2026-11-19", "TP pour jeudi matin"],
    ["Revoir le cours de lundi pour vendredi", "2026-11-20", "Revoir le cours de lundi"],
    ["Pour vendredi", "2026-11-20", "Pour vendredi"], // un titre n'est jamais vide
  ])("« %s »", (text, due, title) => {
    expect(read(text)).toMatchObject({ due, title });
  });

  it.each([
    "TP de réseaux",
    "Exercices 4 à 9",
    "Exercice 3/4",
    "Exposé pour 3 élèves",
    "Le cours de mardi",
    "TP vendredi dernier",
    "TP pour la semaine prochaine",
    "TP pour vendredi prochain", // dans deux jours, ou dans neuf ?
    "TP jeudi ou vendredi",
    "TP pour vendredi 21", // le 21 est un samedi
    "TP pour le 31/02",
    "TP pour le 31 février 2027",
    "TP pour le 3 novembre", // vient de passer
    "Les vendredis",
  ])("reste vide, et le texte entier : « %s »", (text) => {
    expect(read(text)).toMatchObject({ due: null, title: text });
  });

  it("sans le jour du serveur, ne lit aucun jour", () => {
    expect(readPhrase("TP pour demain", { today: undefined, courses: [] }).due).toBeNull();
  });

  it("un examen est « du 3 décembre » ; un devoir, non", () => {
    expect(read("Partiel du 3 décembre", { exam: true })).toMatchObject({ due: "2026-12-03", title: "Partiel du 3 décembre" });
    expect(read("Corrigé du 3 décembre").due).toBeNull();
  });

  it("une date corrigée rend au titre un mot qui n'en était pas une", () => {
    expect(read("Lire Vendredi").title).toBe("Lire");
    expect(read("Lire Vendredi", { corrected: true }).title).toBe("Lire Vendredi");
    expect(read("TP pour vendredi", { corrected: true }).title).toBe("TP");
  });

  it("chaque jour de la semaine, « lundi » est à venir et tombe un lundi", () => {
    for (let day = 16; day <= 22; day += 1) {
      const due = read("TP pour lundi", { today: `2026-11-${String(day)}` }).due;
      expect(due).toBe("2026-11-23");
    }
  });
});

describe("le cours", () => {
  it.each([
    ["TP de réseaux pour vendredi", "Réseaux"],
    ["tp RESEAU", "Réseaux"],
    ["Rapport de bases de données", "Bases de données"],
    ["Exercices de stats", "Statistiques"],
    ["TP d’élec", "Électronique"],
    ["csec507 : rapport", "CSEC507 Cryptographie"],
    ["TP crypto", "CSEC507 Cryptographie"],
    ["TP de SI", "SI"],
  ])("« %s »", (text, name) => {
    expect(read(text).course).toBe(name);
  });

  it.each(["Rendre le TP", "Voir si le TP marche", "Réviser les bases et les stats", ""])("reste vide : « %s »", (text) => {
    expect(read(text).course).toBeNull();
  });

  it("prend le nom le plus long, et rien entre deux noms possibles", () => {
    const courses = [course("Réseaux"), course("Réseaux avancés"), course("Projet A"), course("Projet B")];
    const of = (text: string) => readPhrase(text, { today: TODAY, courses }).course;
    expect(of("TP réseaux avancés")).toBe("Réseaux avancés");
    expect(of("TP réseaux")).toBe("Réseaux");
    expect(of("Rendre le projet")).toBeNull();
  });

  it.each(["csec504", "CSEC 504", "csec-504"])("lit un code écrit autrement : « %s »", (said) => {
    for (const name of ["CSEC 504", "csec504", "CSEC-504"]) {
      const courses = [course(name), course("CSEC 507")];
      expect(readPhrase(`TP 3 de ${said} pour vendredi`, { today: TODAY, courses }).course).toBe(name);
    }
  });

  it("ne prend jamais un numéro pour un autre", () => {
    const of = (text: string, ...names: string[]) => readPhrase(text, { today: TODAY, courses: names.map(course) }).course;
    expect(of("DM de maths 11", "Maths 1")).toBeNull();
    expect(of("DM de maths 1", "Maths 11")).toBeNull();
    expect(of("DM de maths 11", "Maths 1", "Maths 11")).toBe("Maths 11");
    expect(of("TP de csec 507", "CSEC504")).toBeNull();
    expect(of("TP de csec507", "CSEC 504")).toBeNull();
    // Sans numéro dans la phrase, ou dans le nom, il n'y a rien à confondre.
    expect(of("DM de maths", "Maths 1")).toBe("Maths 1");
    expect(of("Réseaux 2 exercices", "Réseaux")).toBe("Réseaux");
    expect(of("dm de m1", "M1")).toBeNull(); // deux signes : écrit pareil, comme « SI »
  });
});
