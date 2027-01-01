const telegram = window.Telegram?.WebApp;
const status = document.querySelector("#app-status");
const dice = document.querySelector("#dice");
const form = document.querySelector("#dice-form");
const button = form.querySelector("button");
let token;
let quote;
let pending;
const leaderboardCategory = document.querySelector("#leaderboard-category");
const leaderboardButton = document.querySelector("#refresh-leaderboard");

async function refreshLeaderboard() {
  const list = document.querySelector("#leaderboard-results");
  const note = document.querySelector("#leaderboard-status");
  leaderboardButton.disabled = true;
  leaderboardCategory.disabled = true;
  note.textContent = "Загружаем рейтинг…";
  list.replaceChildren();
  try {
    const ranking = await request(`/leaderboards/${leaderboardCategory.value}`);
    for (const row of ranking.rows) {
      const entry = document.createElement("li");
      entry.value = row.rank;
      entry.textContent = `${row.name} — ${BigInt(row.score_rc).toLocaleString("ru-RU")} RC${row.is_you ? " (ты)" : ""}`;
      list.append(entry);
    }
    note.textContent = ranking.rows.length ? "" : "Пока нет результатов.";
  } catch (error) {
    note.textContent = error.message;
  } finally {
    leaderboardButton.disabled = false;
    leaderboardCategory.disabled = false;
  }
}

leaderboardCategory.addEventListener("change", refreshLeaderboard);
leaderboardButton.addEventListener("click", refreshLeaderboard);

for (let pocket = 0; pocket <= 36; pocket += 1) {
  form.elements.choice.add(new Option(String(pocket), String(pocket)));
}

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
  const roulette = form.elements.game.value === "roulette";
  const slots = form.elements.game.value === "slots";
  const plinko = form.elements.game.value === "plinko";
  const wheel = form.elements.game.value === "wheel";
  form.elements.stake.step = slots ? "100" : "1";
  for (const label of form.querySelectorAll("[data-dice]")) label.hidden = roulette || slots || plinko || wheel;
  form.querySelector("[data-roulette]").hidden = !roulette;
  for (const label of form.querySelectorAll("[data-plinko]")) label.hidden = !plinko;
  form.querySelector("[data-stake]").hidden = wheel;
  form.querySelector("[data-wheel]").hidden = !wheel;
  for (const label of form.querySelectorAll("[data-dice], [data-plinko], [data-roulette], [data-stake], [data-wheel]")) {
    label.querySelector("input, select").disabled = label.hidden;
  }
  if (wheel) {
    const prizes = form.elements.spin.value === "free" ? "0, 5, 10, 15, 20, 25, 30, 40, 50, 100" : "0, 0, 20, 40, 60, 70, 100, 130, 200, 350";
    document.querySelector("#dice-terms").textContent = `Равновероятные сектора, RC: ${prizes}. Бесплатное вращение обновляется в 00:00 UTC.`;
    return;
  }
  if (plinko) {
    document.querySelector("#dice-terms").textContent = "Сервер рассчитывает путь. Высокий риск повышает выплаты в крайних карманах.";
    return;
  }
  if (slots) {
    document.querySelector("#dice-terms").textContent = "20 линий, ставки кратны 100 RC. ⭐ — wild, 💎 — scatter.";
    return;
  }
  if (roulette) {
    const straight = /^[0-9]+$/.test(form.elements.choice.value);
    document.querySelector("#dice-terms").textContent = form.checkValidity()
      ? `Шанс: ${straight ? "1" : "18"} из 37. Выплата: ${stake * (straight ? 36 : 2)} RC.` : "";
    return;
  }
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
      const game = form.elements.game.value;
      let parameters = {};
      if (game === "roulette") parameters = { choice: form.elements.choice.value };
      if (game === "dice") parameters = { side: form.elements.side.value, chance: Number(form.elements.chance.value) };
      if (game === "plinko") parameters = { rows: Number(form.elements.rows.value), risk: form.elements.risk.value };
      pending = {
        key: crypto.randomUUID(),
        path: `/games/${game}/bets`,
        body: {
          seed_id: quote.seed_id,
          ...(game === "wheel" ? { free: form.elements.spin.value === "free" } : { stake_rc: form.elements.stake.value, ...parameters }),
        },
      };
    }
    for (const input of form.querySelectorAll("input, select")) input.disabled = true;
    const played = await request(pending.path, pending);
    pending = null;
    document.querySelector("#wallet").textContent = `Баланс: ${played.balance} RC`;
    const symbols = { A: "🍒", B: "🍋", C: "🍇", D: "🔔", X: "⭐", S: "💎" };
    let outcome = played.grid ? played.grid.map((row) => row.map((cell) => symbols[cell]).join(" ")).join("\n") : `Число: ${played.roll}`;
    const animation = document.querySelector("#plinko-path");
    animation.replaceChildren();
    const wheelResult = document.querySelector("#wheel-result");
    wheelResult.replaceChildren();
    if (played.sector) {
      outcome = `Сектор: ${played.sector} / 10`;
      const disc = document.createElement("span");
      disc.textContent = String(played.sector);
      disc.style.setProperty("--wheel-turn", `${720 + (played.sector - 1) * 36}deg`);
      wheelResult.append(disc);
    }
    if (played.path) {
      outcome = `Карман: ${played.pocket}\nПуть: ${played.path}`;
      [...played.path].forEach((direction, index) => {
        const step = document.createElement("span");
        step.textContent = direction === "L" ? "↙" : "↘";
        step.style.animationDelay = `${index * 75}ms`;
        animation.append(step);
      });
    }
    result.textContent = `${outcome}\nВыплата: ${played.payout} RC\nSeed ID: ${played.seed_id}\nNonce: ${played.nonce}`;
    telegram?.HapticFeedback?.notificationOccurred(played.payout === "0" ? "warning" : "success");
  } catch (error) {
    if (error.status && error.status < 500) pending = null;
    const freeSpin = form.elements.game.value === "wheel" && form.elements.spin.value === "free";
    result.textContent = pending ? "Ответ не получен. Повтори отправку той же ставки." : error.message;
    if (error.status === 409 && freeSpin) {
      result.textContent = "Бесплатное вращение недоступно. Проверь, не использовано ли оно сегодня, или обнови условия.";
    }
    if (error.status === 409) {
      try { await refreshQuote(); } catch { /* Keep the previous commitment visible. */ }
    }
  } finally {
    for (const input of form.querySelectorAll("input, select")) input.disabled = Boolean(pending || input.closest("[hidden]"));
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
    await refreshLeaderboard();
  } catch (error) {
    status.textContent = error.message;
  }
}

start();
