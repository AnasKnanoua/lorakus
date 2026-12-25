// Donnees inventees, les memes que dans les captures de l'application actuelle.
// Il est 14:20, mercredi 18 novembre. « due » : nombre de jours a partir d'aujourd'hui.
const COURSES={stat:"Statistiques",bdd:"Bases de données",elec:"Électronique",droit:"Droit du numérique",angl:"Anglais"};
const makeData=()=>({
 tasks:[
  {id:"tp3",t:"Compte rendu TP 3",c:"elec",due:-2,min:90},
  {id:"exo",t:"Exercices 4 à 9",c:"stat",due:-1},
  {id:"bourse",t:"Renvoyer le dossier de bourse",due:-4},
  {id:"fiche",t:"Fiche de lecture",c:"angl",due:2,min:45},
  {id:"sql",t:"Projet SQL, partie 2",c:"bdd",due:4,min:180},
  {id:"expose",t:"Exposé sur les cookies",c:"droit",due:6},
  {id:"partiel",t:"Partiel de statistiques",c:"stat",due:7,min:300,exam:1},
  {id:"tp4",t:"TP 4, préparation",c:"elec",due:9,min:60},
  {id:"voca",t:"Contrôle de vocabulaire",c:"angl",due:12,exam:1},
  {id:"dent",t:"Prendre rendez-vous chez le dentiste"},
  {id:"contrat",t:"Relire le contrat de location",due:3},
  {id:"r1",t:"Dessiner l'écran d'accueil",p:"recettes",due:0,min:60},
  {id:"r2",t:"Lister vingt recettes simples",p:"recettes",due:3},
  {id:"r3",t:"Choisir comment ranger les ingrédients",p:"recettes"},
  {id:"r4",t:"Demander l'avis de trois amis",p:"recettes"},
  {id:"r5",t:"Écrire la recherche par ingrédient",p:"recettes",due:10,min:120},
  {id:"r6",t:"Trouver un nom",p:"recettes",done:1},{id:"r7",t:"Regarder les autres applis",p:"recettes",done:1},{id:"r8",t:"Installer les outils",p:"recettes",done:1},
  {id:"p1",t:"Mettre en ligne la galerie d'octobre",p:"photo",due:-3,min:45},
  {id:"p2",t:"Trier les photos",p:"photo",done:1},{id:"p3",t:"Page d'accueil",p:"photo",done:1},{id:"p4",t:"Formulaire d'inscription",p:"photo",done:1},{id:"p5",t:"Logo",p:"photo",done:1},
  {id:"c1",t:"Relire avec le service des stages",p:"cv"},{id:"c2",t:"Réécrire la partie projets",p:"cv",min:45},{id:"c3",t:"Choisir un modèle",p:"cv",done:1},
  {id:"v1",t:"Écrire le plan",p:"video"},{id:"v2",t:"Trouver des images libres",p:"video"},{id:"v3",t:"Enregistrer la voix",p:"video"}],
 projects:[
  {id:"photo",t:"Site du club photo",d:"Une page par sortie, avec les photos des membres",col:3},
  {id:"recettes",t:"Appli de recettes",d:"Trouver quoi cuisiner avec ce qu'il reste dans le frigo",col:1},
  {id:"cv",t:"Refaire mon CV",d:"Version d'une page, pour les stages d'été",idle:16,col:4},
  {id:"video",t:"Vidéo sur les trous noirs",d:"Cinq minutes, pour quelqu'un qui n'y connaît rien",idle:21,col:2}],
 ideas:["Un minuteur qui parle pour les séances de travail","Carte des fontaines à eau du campus","Album partagé pour les vacances","Comparer les prix des paniers de légumes","Un bot qui résume les annonces de l'université","Apprendre à faire du pain au levain","Vendre l'ancien vélo"],
 events:[
  {at:"08:30",end:"10:00",t:"Statistiques",where:"Amphi B",k:"stat"},{at:"10:15",end:"12:15",t:"TP d'électronique",where:"Salle 204",k:"elec"},
  {at:"12:30",end:"13:30",t:"Déjeuner avec Léa",where:"Cafétéria",k:"perso"},{at:"14:00",end:"15:30",t:"Bases de données",where:"Salle 110",k:"bdd"},
  {at:"18:15",end:"19:30",t:"Escalade",where:"Gymnase nord",k:"perso"},{at:"19:30",end:"20:15",t:"Dîner",k:"perso"}],
 plan:[{at:"15:45",end:"17:15",id:"tp3"},{at:"17:20",end:"18:05",id:"fiche"},{at:"20:15",end:"21:15",id:"r1"},{at:"21:20",end:"22:30",id:"sql"}],
 cals:[{id:"edt",t:"Emploi du temps",h:"Google Agenda",col:0,on:1},{id:"club",t:"Club d'escalade",h:"Google Agenda",col:3,on:1},{id:"perso",t:"Perso",h:"Outlook",col:2,on:1,err:1}],
 convs:[["Aujourd'hui",["Réviser le partiel de statistiques","Organise ma journée","Idée de menu pour dimanche"]],["Hier",["Expliquer une jointure SQL","Rappelle-moi le dossier de bourse"]],["Cette semaine",["Plan de l'exposé sur les cookies","Différence entre moyenne et médiane","Corriger mon mail au service des stages","Quels stages en électronique ?","Loi binomiale, exemples"]],["Plus ancien",["Organise ma semaine","Recettes avec des pois chiches","Vocabulaire du chapitre 3","Choisir un ordinateur portable"]]]
});
