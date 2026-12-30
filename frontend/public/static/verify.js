const form = document.querySelector("form");
const output = document.querySelector("#proof");
const encoder = new TextEncoder();
const maxCounter = (1n << 63n) - 1n;

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  output.textContent = "Проверяем…";
  try {
    const fields = new FormData(form);
    const seed = encodeURIComponent(fields.get("seed").trim());
    const response = await fetch(`/api/v1/fairness/commitments/${seed}`);
    if (!response.ok) throw new Error("Commitment не найден или сервер недоступен.");
    const proof = await response.json();
    if (!proof.server_seed) throw new Error("Seed ещё не раскрыт.");

    const nonce = BigInt(fields.get("nonce"));
    const cursor = BigInt(fields.get("cursor"));
    if (nonce < 0n || nonce >= BigInt(proof.next_nonce)) {
      throw new Error("Для этого seed такой nonce не использовался.");
    }
    if (cursor < 0n || cursor > maxCounter) throw new Error("Cursor вне допустимого диапазона.");

    const secret = encoder.encode(proof.server_seed);
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", secret));
    const hex = Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("");
    const expected = fields.get("commitment").trim().toLowerCase();
    const key = await crypto.subtle.importKey("raw", secret, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const signature = await crypto.subtle.sign("HMAC", key, encoder.encode(`${proof.client_seed}:${nonce}:${cursor}`));
    const value = new DataView(signature).getUint32(0, false);
    output.textContent = [
      hex === proof.commitment ? "Commitment совпадает." : "Commitment не совпадает.",
      ...(expected ? [hex === expected ? "Совпадает с commitment до ставки." : "Не совпадает с commitment до ставки."] : []),
      `SHA-256: ${hex}`,
      `Результат: ${value} / 4294967296`,
    ].join("\n");
  } catch (error) {
    output.textContent = error instanceof Error ? error.message : "Проверка не удалась.";
  } finally {
    button.disabled = false;
  }
});
