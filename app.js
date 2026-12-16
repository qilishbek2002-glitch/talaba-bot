"use strict";

const TYPES = [
  {id:"slayd",    ic:"📊", title:"Prezentatsiya", desc:"Tayyor .pptx slayd",            unit:"slayd"},
  {id:"referat",  ic:"📄", title:"Referat",       desc:"Titul, bo'limlar, adabiyotlar",  unit:"bet"},
  {id:"mustaqil", ic:"📝", title:"Mustaqil ish",  desc:"Titul, reja, matn, adabiyotlar", unit:"bet"},
  {id:"kurs",     ic:"📚", title:"Kurs ishi",     desc:"Titul, mundarija, boblar",       unit:"bet"},
  {id:"esse",     ic:"✍️", title:"Esse",          desc:"Insho, erkin mavzu",             unit:"bet"},
];
const LANGS = [["uz","Oʻzbek"],["kaa","Qoraqalpoq"],["kk","Qozoq"],["ru","Rus"],
               ["ky","Qirgʻiz"],["en","Ingliz"],["tk","Turkman"]];
const AMOUNTS = [10000, 20000, 50000, 100000];

let ME = null;
let CUR = TYPES[1];        // tanlangan tur
let LANG = "uz";           // tanlangan til
let POLL = null;

const $ = id => document.getElementById(id);
const fmt = n => (n|0).toLocaleString("ru-RU").replace(/,/g," ");

/* ---------- AUTH / BOOT ---------- */
async function getMe(){
  try{
    const r = await fetch("/api/me", {credentials:"same-origin"});
    if(!r.ok) return null;
    const j = await r.json();
    return j.ok ? j.user : null;
  }catch(e){ return null; }
}

async function boot(){
  let me = await getMe();
  if(me){ enterApp(me); return; }

  const tg = window.Telegram && window.Telegram.WebApp;
  if(tg && tg.initData){
    tg.ready(); try{ tg.expand(); }catch(e){}
    try{
      const r = await fetch("/api/login", {
        method:"POST", credentials:"same-origin",
        headers:{"Content-Type":"application/json"},
        body:JSON.stringify({initData: tg.initData})
      });
      const j = await r.json().catch(()=>({}));
      if(j.ok){ enterApp(j.user); return; }
    }catch(e){}
  }
  showLogin();
}

async function showLogin(){
  $("splash").classList.add("hidden");
  $("loginView").classList.remove("hidden");
  try{
    const r = await fetch("/api/pubconfig");
    const c = await r.json();
    if(c.bot_username){
      const s = document.createElement("script");
      s.src = "https://telegram.org/js/telegram-widget.js?22";
      s.async = true;
      s.setAttribute("data-telegram-login", c.bot_username);
      s.setAttribute("data-size", "large");
      s.setAttribute("data-radius", "12");
      s.setAttribute("data-onauth", "onTelegramAuth(user)");
      s.setAttribute("data-request-access", "write");
      $("tgLoginBtn").appendChild(s);
    }else{
      $("loginHint").textContent = "Botni Telegram'da oching va ilovani ishga tushiring.";
    }
  }catch(e){}
}

window.onTelegramAuth = async function(user){
  try{
    const r = await fetch("/api/login", {
      method:"POST", credentials:"same-origin",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({tg:user})
    });
    const j = await r.json().catch(()=>({}));
    if(j.ok){ enterApp(j.user); }
    else toast("Kirishda xatolik. Qayta urinib ko'ring.");
  }catch(e){ toast("Tarmoq xatosi."); }
};

function enterApp(me){
  ME = me;
  LANG = me.lang || "uz";
  $("splash").classList.add("hidden");
  $("loginView").classList.add("hidden");
  $("app").classList.remove("hidden");
  $("userName").textContent = (me.name || "do'st").split(" ")[0];
  updateBalance(me.balance);
  renderTypes();
  renderLangs();
  renderAmounts();
  renderFree();
  go("home");
}

async function logout(){
  try{ await fetch("/api/logout", {method:"POST", credentials:"same-origin"}); }catch(e){}
  location.reload();
}

/* ---------- RENDER ---------- */
function updateBalance(b){
  ME.balance = b;
  $("balTop").textContent = fmt(b);
  $("balBig").textContent = fmt(b);
}

function renderTypes(){
  $("typeGrid").innerHTML = "";
  TYPES.forEach(t=>{
    const el = document.createElement("div");
    el.className = "type-card";
    el.onclick = ()=>openType(t);
    el.innerHTML = `<div class="type-ic">${t.ic}</div>
      <div><h3>${t.title}</h3><p>${t.desc}</p></div>
      <div class="arrow">›</div>`;
    $("typeGrid").appendChild(el);
  });
}

function renderLangs(){
  const box = $("langChips"); box.innerHTML = "";
  LANGS.forEach(([code,name])=>{
    const c = document.createElement("div");
    c.className = "chip" + (code===LANG ? " active" : "");
    c.textContent = name;
    c.onclick = ()=>{ LANG = code; renderLangs(); };
    box.appendChild(c);
  });
}

function renderAmounts(){
  const box = $("amountChips"); box.innerHTML = "";
  AMOUNTS.forEach(a=>{
    const c = document.createElement("div");
    c.className = "chip";
    c.textContent = fmt(a);
    c.onclick = ()=>{ $("fAmount").value = a; };
    box.appendChild(c);
  });
}

/* ---------- NAV ---------- */
function go(view){
  ["home","form","files","balance"].forEach(v=>{
    const el = $("view-"+v);
    if(el) el.classList.toggle("hidden", v!==view);
  });
  document.querySelectorAll(".bottomnav button").forEach(b=>{
    b.classList.toggle("active", b.dataset.nav===view);
  });
  if(view==="files") loadFiles();
  window.scrollTo(0,0);
}

/* ---------- FORMA ---------- */
function openType(t){
  CUR = t;
  $("formIcon").textContent = t.ic;
  $("formTitle").textContent = t.title;
  $("pagesLabel").textContent = (t.unit==="slayd" ? "Slayd soni" : "Bet soni");
  $("fTopic").value = "";
  $("fSubject").value = "";
  $("fName").value = "";
  $("fExtra").value = "";
  $("fImages").checked = (t.id === "slayd");
  $("fPages").value = Math.max(ME.min_pages, 10);
  calcPrice();
  go("form");
}

function bumpPages(d){
  const inp = $("fPages");
  let v = (parseInt(inp.value,10)||ME.min_pages) + d;
  v = Math.max(ME.min_pages, Math.min(ME.max_pages, v));
  inp.value = v;
  calcPrice();
}
function priceFor(pages){
  const free = ME.free_pages || 0;
  return Math.max(0, pages - free) * ME.price_per_page;
}
function calcPrice(){
  let v = parseInt($("fPages").value,10) || 0;
  v = Math.max(ME.min_pages, Math.min(ME.max_pages, v));
  const full = v * ME.price_per_page;
  const p = priceFor(v);
  const out = $("priceOut");
  if(ME.free_pages && p === 0){
    out.innerHTML = `<s>${fmt(full)} so'm</s> <span class="free-tag">🎁 BEPUL</span>`;
  }else if(ME.free_pages){
    out.innerHTML = `<s>${fmt(full)}</s> ${fmt(p)} so'm <span class="free-tag">−${ME.free_pages} bet bepul</span>`;
  }else{
    out.textContent = fmt(p) + " so'm";
  }
}
function renderFree(){
  const b = $("freeBanner");
  if(ME.free_pages){
    $("freeText").textContent = `${ME.free_pages} betgacha — hech narsa to'lamaysiz.`;
    b.classList.remove("hidden");
  }else b.classList.add("hidden");
}

async function submitOrder(){
  const topic = $("fTopic").value.trim();
  if(!topic){ toast("Mavzu kiriting."); return; }
  let pages = parseInt($("fPages").value,10) || 0;
  pages = Math.max(ME.min_pages, Math.min(ME.max_pages, pages));
  const price = priceFor(pages);
  if(price > 0 && ME.balance < price){
    toast("Balans yetarli emas. To'ldiring.");
    go("balance"); return;
  }
  const btn = $("submitBtn");
  btn.disabled = true; btn.textContent = "⏳ Yuborilmoqda…";

  try{
    const r = await fetch("/api/order", {
      method:"POST", credentials:"same-origin",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        type:CUR.id, topic, subject:$("fSubject").value.trim(),
        student_name:$("fName").value.trim(), language:LANG,
        extra:$("fExtra").value.trim(), images:$("fImages").checked, pages
      })
    });
    const j = await r.json().catch(()=>({}));
    if(j.ok){
      updateBalance(j.balance);
      if(j.free_used){ ME.free_pages = 0; renderFree(); }
      const mins = pages > 25 ? "5–8" : (pages > 12 ? "3–5" : "2–4");
      toast(`✅ Qabul qilindi! ${mins} daqiqada tayyor bo'ladi — Fayllar bo'limida va botda paydo bo'ladi.`);
      go("files");
      startPolling();
    }else if(j.error==="balance"){
      toast("Balans yetarli emas."); go("balance");
    }else if(j.error==="topic"){
      toast("Mavzu kiriting.");
    }else{
      toast("Xatolik. Qayta urinib ko'ring.");
    }
  }catch(e){ toast("Tarmoq xatosi."); }
  btn.disabled = false; btn.textContent = "✅ Topshirish";
}

/* ---------- FAYLLAR ---------- */
async function loadFiles(){
  const box = $("filesList");
  try{
    const r = await fetch("/api/files", {credentials:"same-origin"});
    const j = await r.json();
    const files = (j && j.files) || [];
    if(!files.length){
      box.innerHTML = `<div class="empty">Hali fayl yo'q.<br>Asosiy bo'limdan birини tanlab yarating.</div>`;
      return;
    }
    box.innerHTML = "";
    files.forEach(f=>{
      const isPptx = (f.fname||"").endsWith(".pptx");
      const el = document.createElement("div");
      el.className = "file-card";
      el.innerHTML = `
        <div class="fic">${isPptx?"📊":"📄"}</div>
        <div class="finfo">
          <b>${esc(f.topic||f.fname||"Fayl")}</b>
          <span>${esc(f.fname||"")}</span>
        </div>
        <a class="dl-btn" href="/download/${f.id}">⬇ Yuklab olish</a>`;
      box.appendChild(el);
    });
  }catch(e){
    box.innerHTML = `<div class="empty">Yuklashda xatolik.</div>`;
  }
}
function startPolling(){
  if(POLL) clearInterval(POLL);
  let n = 0;
  POLL = setInterval(async ()=>{
    n++;
    await loadFiles();
    const me = await getMe();
    if(me) updateBalance(me.balance);
    if(n>=40){ clearInterval(POLL); POLL=null; }  // ~10 daqiqa
  }, 15000);
}

/* ---------- TO'LDIRISH ---------- */
async function topup(){
  let amount = parseInt($("fAmount").value,10) || 0;
  if(amount < 1000){ toast("Kamida 1 000 so'm."); return; }
  try{
    const r = await fetch("/api/topup", {
      method:"POST", credentials:"same-origin",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({amount})
    });
    const j = await r.json().catch(()=>({}));
    if(j.ok){
      const info = $("topupInfo");
      info.textContent = j.info;
      info.classList.remove("hidden");
      toast("So'rov yuborildi. Kartaga o'tkazing va chekni botга yuboring.");
    }else{
      toast("Xatolik. Qayta urinib ko'ring.");
    }
  }catch(e){ toast("Tarmoq xatosi."); }
}

/* ---------- UTIL ---------- */
let toastTimer=null;
function toast(msg){
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  if(toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(()=>t.classList.add("hidden"), 4500);
}
function esc(s){ return String(s||"").replace(/[&<>"]/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }

$("fPages").addEventListener("input", calcPrice);
boot();
