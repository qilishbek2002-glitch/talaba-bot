// ====== SOZLAMA ======
// Render bergan backend manzilini shu yerga yozing (oxirida / qo'ymang):
const API = "";  // bir xil server (Render) - manzil kerak emas
// =====================

const tg = window.Telegram.WebApp;
tg.expand();
tg.ready();

let state = {
  type: null,
  pages: 10,
  language: null,
  pricePerPage: 500,
  balance: 0,
  minPages: 5,
  maxPages: 60,
  card: "",
  cardOwner: "",
};

const $ = (id) => document.getElementById(id);

function toast(msg){
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._t);
  t._t = setTimeout(()=>t.classList.remove("show"), 2600);
}

function fmt(n){ return Number(n).toLocaleString("ru-RU").replace(/,/g," "); }

function recalcPrice(){
  const p = Math.max(state.minPages, Math.min(state.maxPages, state.pages|0));
  $("price").textContent = fmt(p * state.pricePerPage);
}

function setBalance(b){
  state.balance = b;
  $("balance").textContent = fmt(b);
}

// ====== BACKEND ======
async function apiPost(path, body){
  const res = await fetch(API + path, {
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body: JSON.stringify({ initData: tg.initData, ...body }),
  });
  return { status: res.status, data: await res.json().catch(()=>({})) };
}

async function loadMe(){
  try{
    const { data } = await apiPost("/api/me", {});
    if(data.ok){
      setBalance(data.balance);
      state.pricePerPage = data.price_per_page;
      state.minPages = data.min_pages;
      state.maxPages = data.max_pages;
      state.card = data.card;
      state.cardOwner = data.card_owner;
      $("per").textContent = fmt(data.price_per_page);
      recalcPrice();
    }
  }catch(e){ toast("Serverga ulanmadi. Internetni tekshiring."); }
}

// ====== TUR TANLASH ======
document.querySelectorAll("#typeGrid .card").forEach(c=>{
  c.onclick = ()=>{
    document.querySelectorAll("#typeGrid .card").forEach(x=>x.classList.remove("active"));
    c.classList.add("active");
    state.type = c.dataset.type;
    tg.HapticFeedback?.selectionChanged();
  };
});

// ====== BETLAR ======
function needBalanceStop(){
  // Balans 0 bo'lsa — bet tanlashda to'xtaydi
  if(state.balance <= 0){
    toast("Avval balansingizni to'ldiring 👇");
    openModal();
    return true;
  }
  return false;
}

document.querySelectorAll("#quickPages button").forEach(b=>{
  b.onclick = ()=>{
    if(needBalanceStop()) return;
    document.querySelectorAll("#quickPages button").forEach(x=>x.classList.remove("active"));
    b.classList.add("active");
    state.pages = parseInt(b.dataset.p);
    $("pages").value = state.pages;
    recalcPrice();
  };
});

$("plus").onclick = ()=>{ if(needBalanceStop())return; state.pages=Math.min(state.maxPages,(state.pages|0)+1); $("pages").value=state.pages; recalcPrice(); };
$("minus").onclick = ()=>{ if(needBalanceStop())return; state.pages=Math.max(state.minPages,(state.pages|0)-1); $("pages").value=state.pages; recalcPrice(); };
$("pages").onfocus = ()=>{ if(needBalanceStop()) $("pages").blur(); };
$("pages").oninput = ()=>{ state.pages = parseInt($("pages").value||"0"); recalcPrice(); };

// ====== TIL ======
document.querySelectorAll("#langChips .chip").forEach(c=>{
  c.onclick = ()=>{
    document.querySelectorAll("#langChips .chip").forEach(x=>x.classList.remove("active"));
    c.classList.add("active");
    state.language = c.dataset.lang;
    tg.HapticFeedback?.selectionChanged();
  };
});

// ====== TO'LDIRISH OYNASI ======
function openModal(){ $("modal").classList.add("show"); }
$("topupBtn").onclick = openModal;
$("closeModal").onclick = ()=> $("modal").classList.remove("show");

$("sendTopup").onclick = async ()=>{
  const amount = parseInt($("amount").value||"0");
  if(amount < 1000){ toast("Kamida 1000 so'm"); return; }
  $("sendTopup").disabled = true;
  try{
    const { data } = await apiPost("/api/topup", { amount });
    if(data.ok){
      const info = $("cardInfo");
      info.textContent = `Kartaga o'tkazing:\n\n${state.card}\n${state.cardOwner}\n\nSumma: ${fmt(amount)} so'm\n\nTo'lagach, chek rasmini botga yuboring. Admin tasdiqlagach balansingizga qo'shiladi.`;
      info.classList.add("show");
      toast("So'rov yuborildi ✅");
    }else{
      toast("Xatolik. Qayta urinib ko'ring.");
    }
  }catch(e){ toast("Serverga ulanmadi."); }
  $("sendTopup").disabled = false;
};

// ====== TOPSHIRISH ======
$("submit").onclick = async ()=>{
  if(!state.type){ toast("Turini tanlang (Slayd, Referat...)"); return; }
  if(!state.language){ toast("Tilni tanlang"); return; }
  const subject = $("subject").value.trim();
  const topic = $("topic").value.trim();
  if(!topic){ toast("Mavzuni yozing"); return; }

  const pages = Math.max(state.minPages, Math.min(state.maxPages, state.pages|0));
  const price = pages * state.pricePerPage;

  if(state.balance < price){
    toast(`Balans yetarli emas. Kerak: ${fmt(price)} so'm`);
    openModal();
    return;
  }

  const order = {
    type: state.type, pages, language: state.language,
    subject, topic,
    student_name: $("name").value.trim(),
    extra: $("extra").value.trim(),
  };

  $("submit").disabled = true;
  $("submit").textContent = "⏳ Yuborilmoqda...";
  try{
    const { status, data } = await apiPost("/api/order", { order });
    if(data.ok){
      setBalance(data.balance);
      tg.HapticFeedback?.notificationOccurred("success");
      toast("Qabul qilindi! Fayl chatga keladi ✅");
      setTimeout(()=>tg.close(), 1800);
    }else if(data.error === "balance"){
      toast("Balans yetarli emas"); openModal();
    }else{
      toast("Xatolik yuz berdi");
    }
  }catch(e){ toast("Serverga ulanmadi."); }
  $("submit").disabled = false;
  $("submit").textContent = "✅ Topshirish";
};

// ====== BOSHLASH ======
loadMe();
