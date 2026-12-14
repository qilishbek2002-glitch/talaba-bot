// Mini App -> ma'lumotni to'g'ridan-to'g'ri BOT ga yuboradi (sendData).
// Login tekshiruvi (initData) KERAK EMAS. Balans manzildan (?bal=) o'qiladi.

const tg = window.Telegram.WebApp;
tg.expand();
tg.ready();

const PRICE_PER_PAGE = 500;
const MIN_PAGES = 5;
const MAX_PAGES = 60;
const MAX_SLIDES = 25;   // slaydda 1 bet = 1 slayd; server ham 25 dan ko'pini qabul qilmaydi
const isSlide = () => state.type === "slayd" || state.type === "canva";
const maxPages = () => isSlide() ? MAX_SLIDES : MAX_PAGES;

const params = new URLSearchParams(location.search);
let balance = parseInt(params.get("bal") || "0");

let state = { type: null, pages: 10, language: null };

const $ = (id) => document.getElementById(id);
function fmt(n){ return Number(n).toLocaleString("ru-RU").replace(/,/g, " "); }

function toast(msg){
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._t);
  t._t = setTimeout(() => t.classList.remove("show"), 2600);
}

function recalcPrice(){
  const p = Math.max(MIN_PAGES, Math.min(maxPages(), state.pages | 0));
  $("price").textContent = fmt(p * PRICE_PER_PAGE);
}

// Balansni ko'rsatish
$("balance").textContent = fmt(balance);
$("per").textContent = fmt(PRICE_PER_PAGE);
recalcPrice();

// ====== TUR ======
document.querySelectorAll("#typeGrid .card").forEach(c => {
  c.onclick = () => {
    document.querySelectorAll("#typeGrid .card").forEach(x => x.classList.remove("active"));
    c.classList.add("active");
    state.type = c.dataset.type;
    if (state.pages > maxPages()){ state.pages = maxPages(); $("pages").value = state.pages; }
    recalcPrice();
    tg.HapticFeedback?.selectionChanged();
  };
});

// ====== BETLAR ======
function needBalanceStop(){
  if (balance <= 0){
    toast("Avval balansingizni to'ldiring 👇");
    openModal();
    return true;
  }
  return false;
}
document.querySelectorAll("#quickPages button").forEach(b => {
  b.onclick = () => {
    if (needBalanceStop()) return;
    document.querySelectorAll("#quickPages button").forEach(x => x.classList.remove("active"));
    b.classList.add("active");
    state.pages = Math.min(maxPages(), parseInt(b.dataset.p));
    $("pages").value = state.pages;
    recalcPrice();
  };
});
$("plus").onclick  = () => { if (needBalanceStop()) return; state.pages = Math.min(maxPages(), (state.pages|0)+1); $("pages").value = state.pages; recalcPrice(); };
$("minus").onclick = () => { if (needBalanceStop()) return; state.pages = Math.max(MIN_PAGES, (state.pages|0)-1); $("pages").value = state.pages; recalcPrice(); };
$("pages").onfocus = () => { if (needBalanceStop()) $("pages").blur(); };
$("pages").oninput = () => { state.pages = parseInt($("pages").value || "0"); recalcPrice(); };

// ====== TIL ======
document.querySelectorAll("#langChips .chip").forEach(c => {
  c.onclick = () => {
    document.querySelectorAll("#langChips .chip").forEach(x => x.classList.remove("active"));
    c.classList.add("active");
    state.language = c.dataset.lang;
    tg.HapticFeedback?.selectionChanged();
  };
});

// ====== TO'LDIRISH ======
function openModal(){ $("modal").classList.add("show"); }
$("topupBtn").onclick = openModal;
$("closeModal").onclick = () => $("modal").classList.remove("show");

$("sendTopup").onclick = () => {
  const amount = parseInt($("amount").value || "0");
  if (amount < 1000){ toast("Kamida 1000 so'm"); return; }
  // Botга yuboramiz -> karta ma'lumoti chatga keladi
  tg.sendData(JSON.stringify({ action: "topup", amount }));
  // sendData ilovani avtomatik yopadi
};

// ====== TOPSHIRISH ======
$("submit").onclick = () => {
  if (!state.type){ toast("Turini tanlang (Slayd, Referat...)"); return; }
  if (!state.language){ toast("Tilni tanlang"); return; }
  const subject = $("subject").value.trim();
  const topic = $("topic").value.trim();
  if (!topic){ toast("Mavzuni yozing"); return; }

  const pages = Math.max(MIN_PAGES, Math.min(maxPages(), state.pages | 0));
  const price = pages * PRICE_PER_PAGE;

  if (balance < price){
    toast(`Balans yetarli emas. Kerak: ${fmt(price)} so'm`);
    openModal();
    return;
  }

  tg.sendData(JSON.stringify({
    action: "order",
    type: state.type,
    pages,
    language: state.language,
    subject,
    topic,
    student_name: $("name").value.trim(),
    extra: $("extra").value.trim(),
    images: $("imagesToggle").checked,
  }));
  // sendData ilovani yopadi, fayl chatga keladi
};
