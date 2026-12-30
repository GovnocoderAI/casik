const telegram = window.Telegram?.WebApp;
const status = document.querySelector("#app-status");
const dice = document.querySelector("#dice");
const form = document.querySelector("#dice-form");
const button = form.querySelector("button");
let token;
let quote;
let pending;

async function request(path, options = {}) {
  const { body, key } = options;
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (key) headers["Idempotency-Key"] = key;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api/v1${path}`, {
    method: body ? "POST" : "GET", headers, cache: "no-store", body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const messages = {
      401: "Сессия истекла. Закрой и снова открой Mini App из меню бота.",
      403: "Доступ к casik ограничен.",
      409: "Ставка недоступна. Проверь баланс и условия.",
      422: "Проверь параметры ставки.",
      503: "Вход через Telegram временно недоступен.",
    };
    const error = new Error(messages[response.status] || "Сервис временно недоступен.");
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function showTerms() {
  const stake = Number(form.elements.stake.value);
  const chance = Number(form.elements.chance.value);
  const range = form.elements.side.value === "under" ? `0–${chance - 1}` : `${100 - chance}–99`;
  document.querySelector("#dice-terms").textContent = form.checkValidity()
    ? `Числа: ${range}. Выплата: ${Math.floor(stake * 97 / chance)} RC.` : "";
}

async function refreshQuote() {
  quote = await request("/games/dice");
  document.querySelector("#commitment").textContent = quote.commitment;
}

form.addEventListener("input", showTerms);
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = document.querySelector("#dice-result");
  button.disabled = true;
  try {
    if (!pending) {
      pending = {
        key: crypto.randomUUID(),
        body: {
          seed_id: quote.seed_id, stake_rc: form.elements.stake.value,
          side: form.elements.side.value, chance: Number(form.elements.chance.value),
        },
      };
    }
    for (const input of form.querySelectorAll("input, select")) input.disabled = true;
    const played = await request("/games/dice/bets", pending);
    pending = null;
    document.querySelector("#wallet").textContent = `Баланс: ${played.balance} RC`;
    result.textContent = `Число: ${played.roll}\nВыплата: ${played.payout} RC\nSeed ID: ${played.seed_id}\nNonce: ${played.nonce}`;
    telegram?.HapticFeedback?.notificationOccurred(played.payout === "0" ? "warning" : "success");
  } catch (error) {
    if (error.status && error.status < 500) pending = null;
    result.textContent = pending ? "Ответ не получен. Повтори отправку той же ставки." : error.message;
    if (error.status === 409) {
      try { await refreshQuote(); } catch { /* Keep the previous commitment visible. */ }
    }
  } finally {
    for (const input of form.querySelectorAll("input, select")) input.disabled = Boolean(pending);
    button.disabled = false;
    button.textContent = pending ? "Повторить отправку" : "Подтвердить ставку";
  }
});

async function start() {
  if (!telegram?.initData) return;
  telegram.ready();
  status.textContent = "Вход через Telegram…";
  try {
    const session = await request("/auth/telegram", { body: { init_data: telegram.initData } });
    token = session.access_token;
    const profile = await request("/me");
    await refreshQuote();
    document.querySelector("#wallet").textContent = `Баланс: ${profile.balance_rc} RC`;
    status.textContent = `Привет, ${profile.first_name}!`;
    dice.hidden = false;
    showTerms();
  } catch (error) {
    status.textContent = error.message;
  }
}

start();
