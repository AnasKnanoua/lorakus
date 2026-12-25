{
const $=i=>document.getElementById(i);
const PAGES=[["Accueil","home","accueil",1],["Menu","choses","menu",1.4],["Ma journée","journee","journee",3.7],["Cours","cours","cours",1.8],["Projets","projets","projets",3.3],["Calendriers","calendriers","calendriers",1],["Conversation","conv:1","conversation",1.2],["Ajouter","add","noter",0]];
const LIKE={a:"Comme Rappels et Réglages d'Apple",b:"Comme Google Agenda",c:"Comme ChatGPT et Things"};
const SLUG={a:"listes",b:"frise",c:"page"};
let page=0,which="a",dark=(document.documentElement.dataset.theme||(matchMedia("(prefers-color-scheme:dark)").matches?"dark":"light"))==="dark";
const show=(app,dir,at)=>{app.dark(dark);if(at==="add"){app.set(dir,"cours");app.sheet={k:"add",type:"devoir",fixed:1,due:2};app.draw()}else app.set(dir,at==="home"?undefined:at==="choses"&&dir!=="c"?"convs":at)};
const minis=[];const ro=new ResizeObserver(l=>{for(const e of l)e.target.firstElementChild.style.transform=`scale(${e.contentRect.width/412})`});
const mini=(el,dir,at)=>{const d=document.createElement("div");d.inert=true;el.append(d);const app=new App(d,{still:true,dir});ro.observe(el);const m={app,dir,at};show(app,dir,at);minis.push(m);return m};
$("pages").innerHTML=PAGES.map((p,i)=>`<button data-p="${i}">${p[0]}</button>`).join("");
$("three").innerHTML=["a","b","c"].map(d=>`<article><button class="mini" data-d="${d}" aria-label="Essayer ${DIRS[d]}"></button><h3>${DIRS[d]}</h3><p>${LIKE[d]}</p><button class="try" data-d="${d}">Essayer</button></article>`).join("");
const top3=[...document.querySelectorAll("#three .mini")].map(e=>mini(e,e.dataset.d,"home"));
$("which").innerHTML=Object.entries(DIRS).map(([k,l])=>`<button data-w="${k}">${l}</button>`).join("");
$("pairs").innerHTML=PAGES.map((p,i)=>`<div><h3>${p[0]}</h3><div><div><span class="mini"><img alt="${p[0]}, application actuelle" data-n="${p[2]}" width="412" height="870"></span><small>Avant${p[3]>1?` : ${String(p[3]).replace(".",",")} écrans de long`:""}</small></div><div><button class="mini" data-i="${i}" aria-label="Ouvrir ${p[0]}, nouvelle version"></button><small></small></div></div></div>`).join("");
const after=[...document.querySelectorAll("#pairs button.mini")].map((e,i)=>mini(e,which,PAGES[i][1]));
const card=(c,ff,n)=>`<div><p>${n}</p><div class="f ${c}" style="${ff}"><span class="t">En retard</span><b>Compte rendu TP 3</b><span>Électronique · 1 h 30</span><b>Exercices 4 à 9</b><span style="margin-bottom:0">Statistiques</span></div></div>`;
$("fonts").innerHTML=card("f1","","Aujourd'hui : Inter, petite")+card("f2","","Inter, vraies tailles de téléphone")+card("f2",'font-family:"Google Sans Flex",sans-serif',"Google Sans Flex, mêmes tailles");
const trial=new App($("stage"),{dir:"a"});
const draw=()=>{
 document.querySelectorAll("[data-p]").forEach((b,i)=>b.setAttribute("aria-pressed",i===page));document.querySelectorAll("[data-m]").forEach(b=>b.setAttribute("aria-pressed",(b.dataset.m==="1")===dark));document.querySelectorAll("[data-w]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.w===which));
 top3.forEach(m=>show(m.app,m.dir,PAGES[page][1]));
 after.forEach((m,i)=>{show(m.app,which,PAGES[i][1]);const v=m.app.host.querySelector(".view"),n=v.scrollHeight/v.clientHeight;m.app.host.closest(".mini").nextElementSibling.textContent="Après"+(PAGES[i][3]>1?` : ${n.toFixed(1).replace(".",",").replace(",0","")} écran${n>=1.95?"s":""}`:"")});
 document.querySelectorAll("#pairs img").forEach(e=>e.src=`avant/${dark?"dark":"light"}-${e.dataset.n}.webp`);trial.dark(dark);$("mode").textContent=dark?"Clair":"Sombre"};
const open=(dir,at)=>{show(trial,dir,at||"home");$("trial").classList.add("on");document.body.classList.add("open");mark()};
const mark=()=>document.querySelectorAll(".strip [data-x]").forEach(b=>b.dataset.x.length===1&&b.setAttribute("aria-pressed",b.dataset.x===trial.dir));
const close=()=>{$("trial").classList.remove("on");document.body.classList.remove("open");history.replaceState(null,"","#")};
const route=()=>{const d=Object.keys(SLUG).find(k=>"#"+SLUG[k]===location.hash);if(d)open(d,"home")};
document.addEventListener("click",e=>{const b=e.target.closest("[data-p],[data-m],[data-w],[data-d],[data-i],[data-x]");if(!b||b.closest("#stage"))return;const s=b.dataset;
 if(s.p){page=+s.p;draw()}else if(s.m){dark=s.m==="1";draw()}else if(s.w){which=s.w;draw()}else if(s.d)open(s.d,PAGES[page][1]);else if(s.i)open(which,PAGES[+s.i][1]);
 else if(s.x==="close")close();else if(s.x==="mode"){dark=!dark;draw()}else if(s.x){const at=trial.at;show(trial,s.x,["accueil","convs",HOME[trial.dir]].includes(at)?"home":at);mark()}});
addEventListener("keydown",e=>e.key==="Escape"&&close());addEventListener("hashchange",route);
draw();route();
}
