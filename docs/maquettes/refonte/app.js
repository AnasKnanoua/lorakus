// Maquette cliquable : un moteur commun, trois facons de presenter (a : listes, b : frise, c : page).
const $ic=n=>`<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n]}</svg>`;
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"})[c]);
const WD=["dimanche","lundi","mardi","mercredi","jeudi","vendredi","samedi"],MO=["janv.","févr.","mars","avr.","mai","juin","juil.","août","sept.","oct.","nov.","déc."];
const day=n=>new Date(Date.UTC(2026,10,18+n));
const when=n=>n==null?"":n===0?"aujourd'hui":n===1?"demain":n===-1?"hier":Math.abs(n)<7?WD[day(n).getUTCDay()]:`${day(n).getUTCDate()} ${MO[day(n).getUTCMonth()]}`;
const cap=s=>s.charAt(0).toUpperCase()+s.slice(1);
const dur=m=>!m?"":m<60?m+" min":Math.floor(m/60)+" h"+(m%60?" "+String(m%60).padStart(2,"0"):"");
const mins=h=>+h.slice(0,2)*60+ +h.slice(3);
const COL={stat:0,bdd:1,elec:2,droit:3,angl:4,perso:5};
const DIRS={a:"Listes",b:"Frise",c:"Page"};
const HOME={a:"choses",b:"journee",c:"accueil"};
const BAR={
 a:[["journee","sun","Ma journée"],["quoi","circle-play","Quoi faire"],["choses","layout-grid","Mes choses"],["convs","message-circle","Discuter"]],
 b:[["journee","calendar-days","Ma journée"],["quoi","circle-play","Quoi faire"],["choses","layout-grid","Mes choses"],["convs","message-circle","Discuter"]],
 c:[["accueil","square-pen","Noter"],["quoi","circle-play","Quoi faire"],["journee","sun","Ma journée"],["choses","layout-grid","Mes choses"]]};
// Le bouton mobile : ce qu'il ajoute depuis chaque page, et s'il est l'action principale de la page.
const ADD={cours:["devoir","Devoir"],projets:["projet","Projet"],idees:["idée","Idée"],calendriers:["calendrier","Calendrier"]};

class App{
 constructor(host,{dir="a",at,still=false,dark=false}={}){
  this.host=host;this.still=still;this.d=makeData();this.stack=[];
  host.classList.add("app");host.addEventListener("click",e=>this.click(e));
  this.set(dir,at||HOME[dir]);this.dark(dark);if(!still)this.drag();
 }
 set(dir,at){this.dir=dir;this.host.dataset.dir=dir;this.stack=[];this.sheet=null;this.skip=0;this.at=at||HOME[dir];this.draw()}
 dark(on){this.host.dataset.mode=on?"dark":"light"}
 go(at,back){if(!back&&at!==this.at)this.stack.push(this.at);this.at=at;this.sheet=null;this.draw(true)}
 task(id){return this.d.tasks.find(t=>t.id===id)}
 open(f=()=>true){return this.d.tasks.filter(t=>!t.done&&f(t))}
 steps(p){return this.d.tasks.filter(t=>t.p===p.id)}
 proj(id){return this.d.projects.find(p=>p.id===id)}
 from(t){return t.c?COURSES[t.c]:t.p?this.proj(t.p).t:""}
 next(){return ["tp3","exo","p1","bourse","r1","fiche"].map(i=>this.task(i)).filter(t=>!t.done)}
 len(t){return dur(t.min)+(t.exam&&t.min?" de révision":"")}
 why(t){return t.due==null?"":t.due<0?`En retard, prévu ${when(t.due)}`:t.due===0?"Pour aujourd'hui":`Pour ${when(t.due)}`}

 draw(top){
  const v=this["v_"+this.at.split(":")[0]](this.at.split(":")[1]);
  const conv=this.at.startsWith("conv:")||this.at==="conv";
  const old=this.host.querySelector(".view")?.scrollTop||0;
  this.host.innerHTML=`<div class="view${conv?" talk":""}" data-at="${this.at.split(":")[0]}">${v}</div>`+(conv?this.composer():"")+(conv?"":this.bar())+(this.showAdd()?this.fab():"")+(this.sheet?this.drawSheet():"")+`<div class="toast" role="status"></div>`;
  const view=this.host.querySelector(".view");view.scrollTop=top?0:old;
  if(top===undefined&&!old)view.scrollTop=0;
  if(conv)view.scrollTop=view.scrollHeight;
  this.place();
  if(this.still)this.host.querySelectorAll("button,input,select").forEach(e=>e.tabIndex=-1);
  this.onchange?.();
 }
 bar(){return `<nav class="bar" aria-label="Aller à">${BAR[this.dir].map(([k,i,l])=>{const on=k===this.at.split(":")[0]||(k==="choses"&&!BAR[this.dir].some(b=>b[0]===this.at.split(":")[0]));return `<button data-go="${k}"${on?' aria-current="page"':""}><i>${$ic(i)}</i>${l}</button>`}).join("")}</nav>`}
 showAdd(){return this.at!=="accueil"&&!this.at.startsWith("conv")&&!(this.dir==="c"&&this.at==="journee")}
 fab(){const a=ADD[this.at],main=a;return `<button class="fab${main?" main":""}" data-do="add">${$ic(a?"plus":"lightbulb")}<b>${a?a[1]:"Noter"}</b></button>`}
 head(t,sub="",right=""){const back=!BAR[this.dir].some(b=>b[0]===this.at);return `<header class="head">${back?`<button class="back" data-do="back" aria-label="Retour">${$ic("chevron-left")}</button>`:""}<div><h1>${t}</h1>${sub?`<p>${sub}</p>`:""}</div>${right}</header>`}
 row(t,{date=1,from=1,at}={}){
  const sub=(t.exam?`<em class="tag">Examen</em>`:"")+[from&&this.from(t),!at&&this.len(t)].filter(Boolean).map(esc).join(" · ")+(at&&t.due<0?`${from&&this.from(t)?" · ":""}<span class="late">en retard</span>`:"");
  return `<li class="row" style="--k:var(--c${t.c?COL[t.c]:t.p?this.proj(t.p).col:5})"><button class="tick" data-do="done" data-id="${t.id}" aria-label="Terminer ${esc(t.t)}"><i>${$ic("check")}</i></button><button class="what" data-do="task" data-id="${t.id}"><b>${esc(t.t)}</b>${sub?`<small>${sub}</small>`:""}</button>${at?`<time>${at}</time>`:date&&t.due!=null?`<time${t.due<0?' class="late"':""}>${when(t.due)}</time>`:""}</li>`}
 group(title,rows,cls=""){return rows.length?`<section class="${cls}">${title?`<h2>${title}</h2>`:""}<ul class="list">${rows.join("")}</ul></section>`:""}
 link(go,icon,label,col,n="",extra=""){return `<li class="row link" style="--k:var(--c${col})"><button class="what" ${go.startsWith("!")?`data-do="${go.slice(1)}"`:`data-go="${go}"`}><i class="badge">${$ic(icon)}</i><b>${label}</b><span>${n}</span>${extra}${$ic("chevron-right")}</button></li>`}

 // ------------------------------------------------------------ accueil / mes choses
 counts(){return{retard:this.open(t=>t.due<0).length,cours:this.open(t=>t.c).length,projets:this.d.projects.length,idees:this.d.ideas.length}}
 slot(t){const p=this.d.plan.find(p=>p.id===t.id);return p&&this.next()[0]===t?`À ${p.at}, après ton cours`:""}
 now(){const t=this.next()[0];return t?`<section class="now"><p>${this.slot(t)||"À faire en premier"}</p><h2 class="big">${esc(t.t)}</h2><p class="sub${t.due<0?" late":""}">${this.why(t)}${t.min?" · "+dur(t.min):""}</p><button class="go" data-do="start" data-id="${t.id}">Je commence</button></section>`:""}
 v_choses(){
  const n=this.counts();
  const lt=f=>{const k=this.open(t=>t.due<0&&f(t)).length;return k?`<em class="late">${k} en retard</em>`:""};
  if(this.dir==="a")return this.head("Mes choses")+this.now()+`<div class="tiles">${[["cours","graduation-cap","Cours",2,lt(t=>t.c)||`<em>${n.cours} à rendre</em>`],["projets","folder","Projets",1,lt(t=>t.p)||`<em>${n.projets} en cours</em>`],["idees","lightbulb","Idées",6,`<em>${n.idees} notées</em>`],["revisions","book-open-check","Révisions",3,`<em>${this.rev?"faites":"à faire"}</em>`]].map(([g,i,l,c,x])=>`<button data-go="${g}" style="--k:var(--c${c})"><i class="badge">${$ic(i)}</i><b>${l}</b>${x}</button>`).join("")}</div>`+
   this.group("",[this.link("calendriers","calendar","Calendriers",0),this.link("reglages","settings","Réglages",5)]);
  const links=[this.link("cours","graduation-cap","Cours",2,n.cours),this.link("projets","folder","Projets",1,n.projets),this.link("idees","lightbulb","Idées",6,n.idees),this.link("revisions","book-open-check","Révisions",3),this.link("calendriers","calendar","Calendriers",0),this.link("reglages","settings","Réglages",5)];
  return this.head("Mes choses")+this.group("",links,"places")+(this.dir==="b"?"":`<section class="talks"><h2>Conversations</h2><button class="new" data-go="conv">${$ic("square-pen")}Nouvelle conversation</button>${this.convList(2)}<button class="more" data-go="convs">Toutes les conversations</button></section>`)}
 v_accueil(){const t=this.next()[0];return `<div class="hello"><h1>Qu'est-ce que tu as en tête ?</h1><label class="write"><textarea id="${this.still?"s":"w"}-say" rows="3" aria-label="Écris ici" placeholder="Une idée, un devoir, une question"></textarea><span><button class="round" data-do="mic" aria-label="Dicter">${$ic("mic")}</button><button class="go" data-do="say">Noter</button></span></label>${t?`<button class="peek" data-go="quoi">${$ic("circle-play")}<span><b>${esc(t.t)}</b><small${t.due<0?` class="late"`:""}>${this.why(t)}</small></span>${$ic("chevron-right")}</button>`:""}</div>`}
 convList(max=9){return this.d.convs.slice(0,max).map(([g,l])=>`<h3>${g}</h3><ul class="list plain">${l.map((t,i)=>`<li class="row"><button class="what" data-go="conv:${g==="Aujourd'hui"&&!i?1:0}"><b>${esc(t)}</b></button></li>`).join("")}</ul>`).join("")}
 v_convs(){return this.head(this.dir==="c"?"Conversations":"Discuter")+`<section class="talks"><button class="new" data-go="conv">${$ic("square-pen")}Nouvelle conversation</button>${this.convList()}</section>`}
 v_reglages(){return this.head("Réglages")+this.group("",[["brain","Mémoire",1],["bell","Notifications",4],["shield-check","Mes données",3]].map(([i,l,c])=>this.link("!later",i,l,c)))+this.group("",[this.link("!later","log-out","Se déconnecter",5)])}

 // ------------------------------------------------------------ quoi faire
 v_quoi(){const l=this.next(),t=l[this.skip%Math.max(l.length,1)];if(!t)return `<div class="one"><h1>Rien ne presse</h1></div>`;
  return `<div class="one"><div>${this.slot(t)?`<p class="slot">${this.slot(t)}</p>`:""}<h1>${esc(t.t)}</h1><p class="${t.due<0?"late":""}">${this.why(t)}</p><p>${[this.from(t),dur(t.min)].filter(Boolean).map(esc).join(" · ")||"&nbsp;"}</p></div><div class="acts"><button class="go" data-do="start" data-id="${t.id}">Je commence</button><button class="alt" data-do="skip">Autre chose</button><button class="alt" data-do="done" data-id="${t.id}">J'ai fini</button></div></div>`}

 // ------------------------------------------------------------ ma journee
 v_journee(off){
  const d=this.d,ev=d.events,now=ev.find(e=>mins(e.at)<=860&&mins(e.end)>860),past=ev.filter(e=>mins(e.end)<=860);
  const plan=d.plan.map(p=>({...p,task:this.task(p.id)})).filter(p=>!p.task.done),after=[...ev.filter(e=>mins(e.at)>860),...plan].sort((a,b)=>mins(a.at)-mins(b.at));
  const placed=new Set(d.plan.map(p=>p.id)),late=this.open(t=>t.due<0&&!placed.has(t.id));
  const org=`<button class="org" data-go="conv:2">${$ic("sparkles")}Organiser</button>`,alert=late.length?`<button class="alert" data-do="late"><b>${late.length} en retard</b>${$ic("chevron-right")}</button>`:"";
  const evRow=e=>`<li class="row ev" style="--k:var(--c${COL[e.k]})"><i class="stripe"></i><div class="what"><b>${esc(e.t)}</b>${e.where?`<small>${e.where}</small>`:""}</div><time>${e.at}</time></li>`;
  const tl=x=>x.map(m=>m.task?this.row(m.task,{at:m.at}):evRow(m));
  if(this.dir==="b")return this.frise(+off||0,{now,past,after,alert,org});
  const pastBlock=`<details class="past"><summary>Déjà passé<span>${past.length}</span></summary><ul class="list">${tl(past).join("")}</ul></details>`;
  if(this.dir==="a")return this.head("Ma journée","Mercredi 18 novembre")+
   `<section class="live" style="--k:var(--c1)"><p>Jusqu'à ${now.end}</p><h2 class="big">${now.t}</h2><p>${now.where}</p><div class="fill"><i style="width:22%"></i></div></section>`+alert+this.group("Ensuite",tl(after))+pastBlock+org;
  const first=plan[0];
  return this.head("Ma journée","Mercredi 18 novembre")+
   `<section class="agenda"><b>${now.t}</b><p>En ce moment, jusqu'à ${now.end}</p></section>`+alert+
   (first?`<section class="first"><h2 class="big">${esc(first.task.t)}</h2><p>À ${first.at} · ${dur(first.task.min)}${first.task.due<0?` · <span class="late">en retard</span>`:""}</p><button class="go" data-do="start" data-id="${first.task.id}">Je commence</button></section>`:"")+
   this.group("Ensuite",tl(after.filter(x=>x!==first)))+org}
 frise(off,{after,now,alert,org}){
  const H0=14,PX=68,y=h=>(mins(h)/60-H0)*PX,week=[-2,-1,0,1,2,3,4];
  const strip=`<div class="week" role="group" aria-label="Jour">${week.map(n=>`<button data-go="journee:${n}"${n===off?' aria-current="date"':""} aria-label="${WD[day(n).getUTCDay()]} ${day(n).getUTCDate()}"><small>${WD[day(n).getUTCDay()][0].toUpperCase()}</small><b>${day(n).getUTCDate()}</b></button>`).join("")}</div>`;
  const head=`<header class="head"><div><h1>${off?cap(WD[day(off).getUTCDay()])+" "+day(off).getUTCDate():"Aujourd'hui"}</h1></div></header>`+strip;
  if(off){const l=this.open(t=>t.due===off);return head+(l.length?this.group("À rendre",l.map(t=>this.row(t,{date:0}))):`<p class="none">Rien à rendre ce jour-là.</p>`)}
  const sm=e=>mins(e.end)-mins(e.at)<60?" sm":"",ev=(e,cls="")=>`<div class="blk ${cls}${sm(e)}" style="--k:var(--c${COL[e.k]});top:${y(e.at)}px;height:${y(e.end)-y(e.at)-3}px"><b>${esc(e.t)}</b><small>${e.at} – ${e.end}${e.where?" · "+e.where:""}</small></div>`;
  const tk=p=>`<div class="blk todo${sm(p)}" style="--k:var(--c${p.task.c?COL[p.task.c]:this.proj(p.task.p).col});top:${y(p.at)}px;height:${y(p.end)-y(p.at)-3}px"><button class="tick" data-do="done" data-id="${p.id}" aria-label="Terminer ${esc(p.task.t)}"><i>${$ic("check")}</i></button><button class="what" data-do="task" data-id="${p.id}"><b>${esc(p.task.t)}</b><small>${p.at} – ${p.end}${p.task.due<0?` · <span class="late">en retard</span>`:""}</small></button></div>`;
  return head+alert+
   `<div class="grid" style="height:${9*PX}px">${Array.from({length:9},(_,i)=>`<span class="h" style="top:${i*PX}px">${H0+i}:00</span>`).join("")}${ev(now,"on")}${after.map(m=>m.task?tk(m):ev(m)).join("")}<div class="nowline" style="top:${y("14:20")}px"></div></div>`+org}

 // ------------------------------------------------------------ cours, projets, idees, calendriers, revisions
 v_cours(){const l=this.open(t=>t.c).sort((a,b)=>a.due-b.due),late=l.filter(t=>t.due<0),wk=l.filter(t=>t.due>=0&&t.due<7),far=l.filter(t=>t.due>=7);
  if(this.dir==="b"){const by=[...new Set(l.filter(t=>t.due>=0).map(t=>t.due))];
   const card=t=>`<div class="card" style="--k:var(--c${COL[t.c]})"><button class="tick" data-do="done" data-id="${t.id}" aria-label="Terminer ${esc(t.t)}"><i>${$ic("check")}</i></button><button class="what" data-do="task" data-id="${t.id}"><b>${esc(t.t)}</b><small>${t.exam?`<em class="tag">Examen</em>`:""}${[COURSES[t.c],this.len(t)].filter(Boolean).join(" · ")}</small></button>${t.due<0?`<time class="late">${when(t.due)}</time>`:""}</div>`;
   return this.head("Cours")+(late.length?`<section class="red over"><h2>En retard</h2>${late.map(card).join("")}</section>`:"")+by.map(n=>`<div class="dayrow"><div class="dd"><small>${WD[day(n).getUTCDay()].slice(0,3)}.</small><b>${day(n).getUTCDate()}</b></div><div>${l.filter(t=>t.due===n).map(card).join("")}</div></div>`).join("")}
  return this.head("Cours")+this.group("En retard",late.map(t=>this.row(t)),"red")+this.group("7 prochains jours",wk.map(t=>this.row(t)))+this.group("Plus tard",far.map(t=>this.row(t)))}
 v_projets(){const f=(p)=>{const s=this.steps(p),o=s.filter(t=>!t.done).sort((a,b)=>(a.due??99)-(b.due??99)),n=o[0],k=s.length-o.length,pc=s.length?Math.round(100*k/s.length):0;
   return `<li class="proj${p.idle?" idle":""}" style="--k:var(--c${p.col})"><button data-go="projet:${p.id}"><i class="pie">${$ic("folder")}</i><b>${esc(p.t)}</b><span class="bar-p"><i style="width:${pc}%"></i></span><small>${n?esc(n.t):"Tout est fait"}</small>${n&&n.due<0?`<time class="late">en retard</time>`:`<time>${s.length?`${k} sur ${s.length}`:""}</time>`}${$ic("chevron-right")}</button></li>`};
  const g=(t,l)=>l.length?`<section><h2>${t}</h2><ul class="projs">${l.map(f).join("")}</ul></section>`:"";
  return this.head("Projets")+g("En cours",this.d.projects.filter(p=>!p.idle))+g("En pause",this.d.projects.filter(p=>p.idle))}
 v_projet(id){const p=this.proj(id),s=this.steps(p),o=s.filter(t=>!t.done).sort((a,b)=>(a.due??99)-(b.due??99)),k=s.filter(t=>t.done);
  return this.head(esc(p.t),p.d?esc(p.d):"")+(o.length?this.group("Prochaine étape",[this.row(o[0],{from:0})],"lead"):"")+this.group("Ensuite",o.slice(1).map(t=>this.row(t,{from:0})))+`<form class="quick" data-form="step" data-id="${id}"><input id="${this.still?"s":"w"}-step" aria-label="Ajouter une étape" placeholder="Ajouter une étape" autocomplete="off"><button class="round" aria-label="Ajouter">${$ic("plus")}</button></form>`+(k.length?`<details class="past"><summary>Terminé<span>${k.length}</span></summary><ul class="list">${k.map(t=>`<li class="row ok"><span class="tick"><i>${$ic("check")}</i></span><div class="what"><b>${esc(t.t)}</b></div></li>`).join("")}</ul></details>`:"")}
 v_idees(){return this.head("Idées")+`<section><ul class="list ideas">${this.d.ideas.map((t,i)=>`<li class="row"><button class="what" data-do="idea" data-id="${i}"><b>${esc(t)}</b></button></li>`).join("")}</ul></section>`}
 v_calendriers(){const r=c=>c.err?`<li class="row cal"><span class="tick warn">${$ic("triangle-alert")}</span><div class="what"><b>${esc(c.t)}</b><small>Ne se met plus à jour</small></div><button class="fix" data-do="calopen" data-id="${c.id}">Réparer</button></li>`:`<li class="row cal${c.on?" on":""}" style="--k:var(--c${c.col})"><button class="tick" data-do="cal" data-id="${c.id}" role="checkbox" aria-checked="${!!c.on}" aria-label="Afficher ${c.t}"><i>${$ic("check")}</i></button><button class="what" data-do="calopen" data-id="${c.id}"><b>${esc(c.t)}</b><small>${this.dir==="b"?"À jour":esc(c.h)}</small></button></li>`;
  const by=this.dir==="b"?[...new Set(this.d.cals.map(c=>c.h))]:[""];return this.head("Calendriers")+by.map(h=>this.group(h,this.d.cals.filter(c=>!h||c.h===h).map(r))).join("")}
 v_revisions(){return this.head("Révisions")+`<div class="rev"><button class="go" data-do="later">Ouvrir mes révisions</button><button class="alt" data-do="revdone">${this.rev?"Session faite aujourd'hui":"Session faite"}</button></div>`+this.group("Rappel",[["Heure","18:00"],["Jours","Lundi à vendredi"]].map(([a,b])=>`<li class="row link"><button class="what" data-do="later"><b>${a}</b><span>${b}</span>${$ic("chevron-right")}</button></li>`))}

 // ------------------------------------------------------------ conversation
 v_conv(k){
  const top=t=>`<header class="ctop"><button class="back" data-do="back" aria-label="Retour">${$ic("chevron-left")}</button><b>${t}</b><button class="back" data-go="conv" aria-label="Nouvelle conversation">${$ic("square-pen")}</button></header>`;
  this.talk??={};const extra=(this.talk[k]||[]).map(([w,t])=>`<div class="${w}">${esc(t)}</div>`).join("");
  if(k==="1")return top("Réviser le partiel de statistiques")+`<div class="msgs"><div class="me">J'ai mon partiel de statistiques mercredi prochain. Par quoi je commence ?</div><div class="it"><p>Pour ce partiel, d'abord <strong>les exercices 4 à 9</strong> : ils en couvrent la moitié.</p><p>Ensuite, trois séances d'environ 1 h 30 :</p><ol><li><strong>Jeudi</strong> : loi binomiale et espérance</li><li><strong>Samedi</strong> : intervalles de confiance</li><li><strong>Mardi</strong> : un sujet blanc, en temps réel</li></ol></div><div class="me">Rappelle-moi jeudi à 18 h.</div>${this.ok?`<div class="it"><p class="okd">${$ic("check")}Rappel créé, jeudi à 18:00</p></div>`:`<div class="ask"><b>Réviser la loi binomiale</b><p>Rappel, jeudi à 18:00</p><div><button class="alt" data-do="no">Refuser</button><button class="go" data-do="yes">Confirmer</button></div></div>`}${extra}</div>`;
  if(k==="2")return top("Organise ma journée")+`<div class="msgs"><div class="me">Organise ma journée.</div><div class="it"><p>Voici ce que je te propose après ton cours :</p><ol><li><strong>15:45</strong> Compte rendu TP 3</li><li><strong>17:20</strong> Fiche de lecture</li><li><strong>20:15</strong> Dessiner l'écran d'accueil</li><li><strong>21:20</strong> Projet SQL, partie 2</li></ol><p>Tu veux changer quelque chose ?</p></div>${extra}</div>`;
  return top(k==="0"?"Conversation":"Nouvelle conversation")+`<div class="msgs">${extra||`<div class="empty"><h1>Je t'écoute</h1>${["Organise ma journée","Aide-moi à commencer","Qu'est-ce qui presse ?"].map(t=>`<button data-do="ask">${t}</button>`).join("")}</div>`}</div>`}
 composer(){return `<form class="composer" data-form="talk"><input id="${this.still?"s":"w"}-talk" aria-label="Écris à Lorakus" placeholder="Écris à Lorakus" autocomplete="off"><button type="button" class="round" data-do="mic" aria-label="Dicter">${$ic("mic")}</button><button class="round send" aria-label="Envoyer">${$ic("arrow-up")}</button></form>`}

 // ------------------------------------------------------------ feuilles
 drawSheet(){const s=this.sheet;let b="";
  if(s.k==="add"){const T=[["idée","lightbulb"],["devoir","graduation-cap"],["projet","folder"]];
   b=s.type==="calendrier"?`<h2>Ajouter un calendrier</h2><form data-form="cal"><label>Nom<input id="w-cname" autocomplete="off" placeholder="Emploi du temps"></label><label>Lien iCal<input id="w-curl" inputmode="url" autocomplete="off" placeholder="https://"></label><button class="go">Ajouter</button></form>`
    :`<form data-form="add"><textarea id="w-add" rows="2" aria-label="À noter" placeholder="${{idée:"Quelle idée ?",devoir:"Quel devoir ?",projet:"Quel projet ?"}[s.type]}">${esc(s.text||"")}</textarea>${s.fixed?"":`<div class="seg" role="group" aria-label="Type">${T.map(([t,i])=>`<button type="button" data-do="type" data-id="${t}" aria-pressed="${t===s.type}">${$ic(i)}${cap(t)}</button>`).join("")}</div>`}${s.type==="devoir"?`<div class="chips" role="group" aria-label="Pour quand">${[[1,"Demain"],[2,"Vendredi"],[5,"Lundi"],[7,"Dans 7 jours"]].map(([n,l])=>`<button type="button" data-do="due" data-id="${n}" aria-pressed="${n===s.due}">${l}</button>`).join("")}</div><div class="chips" role="group" aria-label="Cours">${Object.entries(COURSES).map(([k,l])=>`<button type="button" data-do="course" data-id="${k}" aria-pressed="${k===s.c}">${l}</button>`).join("")}</div>`:""}<div class="end"><button type="button" class="round" data-do="mic" aria-label="Dicter">${$ic("mic")}</button><button class="go"${s.text?"":" disabled"}>Noter</button></div></form>`}
  if(s.k==="task"){const t=this.task(s.id);b=`<h2>${esc(t.t)}</h2><p class="meta">${[this.from(t),dur(t.min)].filter(Boolean).map(esc).join(" · ")}</p>${t.due!=null?`<p class="meta${t.due<0?" late":""}">${this.why(t)}</p>`:""}<div class="acts"><button class="go" data-do="start" data-id="${t.id}">Je commence</button><button class="alt" data-do="done" data-id="${t.id}">J'ai fini</button><button class="alt" data-do="later">Modifier</button></div><button class="del" data-do="del" data-id="${t.id}">Supprimer</button>`}
  if(s.k==="late")b=`<h2>En retard</h2><ul class="list">${this.open(t=>t.due<0&&!this.d.plan.some(p=>p.id===t.id)).map(t=>this.row(t)).join("")}</ul>`;
  if(s.k==="idea")b=`<h2>${esc(this.d.ideas[s.id])}</h2><div class="acts"><button class="go" data-do="promote" data-id="${s.id}">En faire un projet</button><button class="alt" data-do="dropidea" data-id="${s.id}">Archiver</button></div>`;
  if(s.k==="cal"){const c=this.d.cals.find(c=>c.id===s.id);b=`<h2>${esc(c.t)}</h2><p class="meta">${esc(c.h)}</p>${c.err?`<p class="meta late">L'adresse ne répond plus</p>`:""}<div class="acts"><button class="go" data-do="later">${c.err?"Changer l'adresse":"Mettre à jour"}</button></div><button class="del" data-do="delcal" data-id="${c.id}">Supprimer</button>`}
  return `<div class="veil" data-do="close"></div><div class="sheet" role="dialog" aria-modal="true"><i class="grab"></i><button class="x" data-do="close" aria-label="Fermer">${$ic("x")}</button>${b}</div>`}
 addSheet(){return{k:"add",type:ADD[this.at]?.[0]||"idée",fixed:!!ADD[this.at]}}
 show(s){this.sheet=s;this.draw();if(s?.k==="add")this.host.querySelector(".sheet textarea,.sheet input")?.focus({preventScroll:true})}
 toast(t,undo){const e=this.host.querySelector(".toast");clearTimeout(this.tt);e.innerHTML=`<span>${esc(t)}</span>${undo?`<button data-do="undo">Annuler</button>`:""}`;e.classList.add("on");this.undo=undo;this.tt=setTimeout(()=>this.host.querySelector(".toast")?.classList.remove("on"),undo?5000:2500)}

 click(e){
  if(this.still||this.dragged){this.dragged=false;return}
  const b=e.target.closest("[data-go],[data-do]");if(!b||!this.host.contains(b))return;
  if(b.dataset.go!==undefined){const g=b.dataset.go;if(BAR[this.dir].some(x=>x[0]===g))this.stack=[];if(g==="quoi")this.skip=0;return this.go(g,g.startsWith("journee:")&&this.at.startsWith("journee"))}
  const id=b.dataset.id,D=this.d;
  const back=(msg,fn)=>{const copy=JSON.stringify(D);fn();this.sheet=null;this.draw();this.toast(msg,()=>{this.d=JSON.parse(copy);this.draw()})};
  ({
   back:()=>this.go(this.stack.pop()||HOME[this.dir],true),
   add:()=>this.show(this.addSheet()),
   close:()=>this.show(null),task:()=>this.show({k:"task",id}),late:()=>this.show({k:"late"}),idea:()=>this.show({k:"idea",id}),calopen:()=>this.show({k:"cal",id}),
   type:()=>{const s=this.sheet;s.text=this.host.querySelector("#w-add").value;s.type=id;this.show(s)},
   due:()=>{const s=this.sheet;s.text=this.host.querySelector("#w-add").value;s.due=+id;this.show(s)},
   course:()=>{const s=this.sheet;s.text=this.host.querySelector("#w-add").value;s.c=s.c===id?null:id;this.show(s)},
   done:()=>{const t=this.task(id),fin=()=>back("Terminé",()=>{this.task(id).done=1;this.skip=0});if(b.classList.contains("tick")){b.classList.add("hit");setTimeout(fin,260)}else fin()},
   del:()=>back("Supprimé",()=>{D.tasks=D.tasks.filter(t=>t.id!==id);D.plan=D.plan.filter(p=>p.id!==id)}),
   start:()=>{this.sheet=null;this.draw();this.toast("C'est parti. Je ne te dérange plus.")},
   skip:()=>{this.skip++;this.draw(true)},
   cal:()=>{const c=D.cals.find(c=>c.id===id);c.on=c.on?0:1;this.draw()},
   delcal:()=>back("Calendrier supprimé",()=>{D.cals=D.cals.filter(c=>c.id!==id)}),
   promote:()=>{const n=D.ideas[id];back("Projet créé",()=>{D.ideas.splice(id,1);D.projects.unshift({id:"n"+Date.now(),t:n,col:0})})},
   dropidea:()=>back("Archivée",()=>D.ideas.splice(id,1)),
   revdone:()=>{this.rev=!this.rev;this.draw()},
   yes:()=>{this.ok=1;this.draw()},no:()=>{this.ok=0;this.toast("Refusé, rien n'est créé.")},
   ask:()=>this.say(b.textContent),
   say:()=>{const f=this.host.querySelector("#w-say"),v=f.value.trim();if(!v)return f.focus();if(v.endsWith("?")){this.go("conv");this.say(v)}else{this.save("idée",v)}},
   mic:()=>this.toast("La dictée ne marche pas dans la maquette."),later:()=>{this.sheet=null;this.draw();this.toast("Pas dessiné dans la maquette.")},
   undo:()=>{this.undo?.();this.undo=null}
  })[b.dataset.do]?.()}
 say(t){const k=this.at.split(":")[1];this.talk??={};(this.talk[k]??=[]).push(["me",t],["it","Dans la vraie application, Lorakus répond ici."]);this.draw()}
 save(type,v,s={}){const D=this.d,copy=JSON.stringify(D);
  if(type==="devoir")D.tasks.push({id:"n"+Date.now(),t:v,c:s.c||"stat",due:s.due});else if(type==="projet")D.projects.unshift({id:"n"+Date.now(),t:v,col:0});else D.ideas.unshift(v);
  this.sheet=null;this.draw();this.toast({devoir:"Noté dans Cours",projet:"Noté dans Projets",idée:"Noté dans Idées"}[type],()=>{this.d=JSON.parse(copy);this.draw()})}
 submit(e){e.preventDefault();const f=e.target,k=f.dataset.form,i=f.querySelector("input,textarea"),v=i.value.trim();if(!v)return i.focus();
  if(k==="add"&&this.sheet.type==="devoir"&&this.sheet.due==null){this.host.querySelector(".chips").classList.add("ask-date");return this.toast("Choisis pour quand.")}
  if(k==="add")this.save(this.sheet.type,v,this.sheet);
  if(k==="talk")this.say(v);
  if(k==="step"){this.d.tasks.push({id:"n"+Date.now(),t:v,p:f.dataset.id});this.draw()}
  if(k==="cal"){this.d.cals.push({id:"n"+Date.now(),t:v,h:"Google Agenda",col:4,on:1});this.sheet=null;this.draw();this.toast("Calendrier ajouté")}}

 // Appui long : le bouton se souleve, suit le doigt, puis se pose sur le bord le plus proche.
 place(){const f=this.host.querySelector(".fab");if(!f||this.still)return;let p=null;try{p=JSON.parse(localStorage.getItem("refonte-bouton"))}catch{}
  if(!p)return;const H=this.host.clientHeight,top=Math.min(Math.max(p.y*H,70),H-(this.at==="quoi"?316:150));f.style.top=top+"px";f.style.bottom="auto";if(p.left){f.style.left="16px";f.style.right="auto"}}
 drag(){let f=null,t,x0,y0,box,lift=false;const h=this.host;
  h.addEventListener("submit",e=>this.submit(e));
  h.addEventListener("input",e=>{const v=e.target.value.trim();if(e.target.id==="w-add")h.querySelector(".end .go").disabled=!v;if(e.target.id==="w-say")h.querySelector(".write .go").textContent=v.endsWith("?")?"Demander":"Noter"});
  h.addEventListener("contextmenu",e=>{if(e.target.closest(".fab"))e.preventDefault()});
  // Au doigt, on gere tout nous-memes : l'appui long du navigateur avalait le toucher suivant.
  h.addEventListener("touchstart",e=>{if(e.target.closest(".fab"))e.preventDefault()},{passive:false});
  h.addEventListener("pointerdown",e=>{f=e.target.closest(".fab");this.dragged=false;if(!f)return;x0=e.clientX;y0=e.clientY;lift=false;const id=e.pointerId;
   t=setTimeout(()=>{lift=true;box=f.getBoundingClientRect();f.setPointerCapture?.(id);f.classList.add("lift");navigator.vibrate?.(12)},420)});
  h.addEventListener("pointermove",e=>{if(!f)return;if(!lift){if(Math.hypot(e.clientX-x0,e.clientY-y0)>12){clearTimeout(t);f=null}return}
   const r=h.getBoundingClientRect(),k=r.width/h.offsetWidth;f.style.left=(box.left-r.left+e.clientX-x0)/k+"px";f.style.top=(box.top-r.top+e.clientY-y0)/k+"px";f.style.right=f.style.bottom="auto"});
  const up=e=>{clearTimeout(t);if(f&&!lift&&e.type==="pointerup"&&e.pointerType!=="mouse"){f=null;return this.show(this.addSheet())}if(f&&lift){const r=h.getBoundingClientRect(),b=f.getBoundingClientRect();this.dragged=true;setTimeout(()=>this.dragged=false,60);
    try{localStorage.setItem("refonte-bouton",JSON.stringify({left:b.left+b.width/2<r.left+r.width/2,y:(b.top-r.top)/r.height}))}catch{}
    f.classList.remove("lift");f.style.left=f.style.right="";this.place()}f=null};
  h.addEventListener("pointerup",up);h.addEventListener("pointercancel",up)}
}
