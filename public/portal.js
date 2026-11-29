import {api, authLock, ensureSession, refreshMargin} from "./session.js";
import {setupGameFullscreen} from "./game-fullscreen.js";

const $ = (id) => document.getElementById(id);
const player = document.body.dataset.page === "player";
const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("arcade-session") : null;
let refreshTimer;
let sessionActive = false;
let leaving = false;

function showAccount(session) {
  sessionActive = true;
  $("account-email").textContent = session.email;
  document.querySelector(".account").hidden = false;
  clearTimeout(refreshTimer);
  const renewIn = session.access_expires_in - (session.can_refresh ? refreshMargin : -1);
  refreshTimer = setTimeout(renewSession, Math.max(1, renewIn) * 1000);
}

function signInAgain() {
  if (leaving) return;
  leaving = true;
  clearTimeout(refreshTimer);
  if (player) {
    $("game-stage").remove();
    location.replace("/?next=" + encodeURIComponent(location.pathname));
  } else {
    location.reload();
  }
}

async function renewSession() {
  if (!sessionActive || leaving) return;
  try {
    const session = await ensureSession();
    if (leaving) return;
    if (session) showAccount(session);
    else signInAgain();
  } catch {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(renewSession, 5000);
  }
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) renewSession();
});
channel?.addEventListener("message", (event) => {
  if (event.data === "logout" && sessionActive) signInAgain();
});
$("logout").addEventListener("click", async () => {
  $("logout").disabled = true;
  try {
    await authLock(() => api("/api/auth/logout", {method: "POST"}));
    channel?.postMessage("logout");
    signInAgain();
  } catch {
    $("page-status").textContent = "Не удалось выйти. Попробуйте ещё раз.";
    $("logout").disabled = false;
  }
});

function gameCard(game) {
  const card = $("game-card-template").content.firstElementChild.cloneNode(true);
  card.querySelector(".game-cover").src = game.image;
  card.querySelector("h2").textContent = game.title;
  const status = card.querySelector("p");
  status.textContent = game.available ? game.description : "Сборка пока недоступна";
  status.hidden = false;
  if (game.available) {
    const link = card.querySelector("a");
    link.href = game.play_url;
    link.hidden = false;
  }
  return card;
}

async function showGames(session) {
  showAccount(session);
  const games = await api("/api/games");
  if (player) {
    const game = games.find(({play_url}) => location.pathname === play_url);
    if (!game?.available) {
      $("page-status").textContent = "Сборка игры недоступна.";
      return;
    }
    $("game-title").textContent = game.title;
    document.title = game.title + " · Vio Games";
    const frame = $("game-frame");
    frame.title = game.title;
    setupGameFullscreen($("game-stage"), frame, $("expand-game"), $("collapse-game"));
    $("game-stage").hidden = false;
    frame.src = game.frame_url;
    $("restart-game").hidden = false;
    $("restart-game").addEventListener("click", async () => {
      try {
        if (await ensureSession()) frame.src = game.frame_url;
        else signInAgain();
      } catch {
        showConnectionError();
      }
    });
    return;
  }
  const next = new URLSearchParams(location.search).get("next");
  if (games.some(({play_url, available}) => available && next === play_url)) {
    location.replace(next);
    return;
  }
  $("game-list").replaceChildren(...games.map(gameCard));
  $("login").hidden = true;
  $("workspace").hidden = false;
}

function setupCodeField(code) {
  const slots = [...document.querySelectorAll(".otp-slot")];

  function paintCode() {
    const start = code.selectionStart ?? code.value.length;
    const end = code.selectionEnd ?? start;
    for (const [index, slot] of slots.entries()) {
      const digit = code.value[index] ?? "";
      slot.textContent = digit;
      slot.classList.toggle("is-filled", Boolean(digit));
      slot.classList.toggle("is-active", index === Math.min(start, slots.length - 1));
      slot.classList.toggle("is-selected", index >= start && index < end);
    }
  }

  code.addEventListener("input", () => {
    const caret = code.value.slice(0, code.selectionStart).replace(/[^0-9]/g, "").length;
    const digits = code.value.replace(/[^0-9]/g, "").slice(0, slots.length);
    if (digits !== code.value) {
      code.value = digits;
      code.setSelectionRange(caret, caret);
    }
    if (code.hasAttribute("aria-invalid")) {
      code.removeAttribute("aria-invalid");
      $("auth-status").textContent = "";
    }
    paintCode();
  });
  code.addEventListener("click", (event) => {
    if (event.detail !== 1 || code.selectionStart !== code.selectionEnd) return;
    const slot = slots.findIndex((item) => event.clientX <= item.getBoundingClientRect().right);
    const index = Math.min(slot < 0 ? slots.length - 1 : slot, code.value.length);
    code.setSelectionRange(index, Math.min(index + 1, code.value.length));
    paintCode();
  });
  for (const event of ["focus", "keyup", "select", "change"]) code.addEventListener(event, paintCode);
  return paintCode;
}

function setupLogin() {
  const code = $("code");
  const paintCode = setupCodeField(code);
  let recipient;
  let resendAt = 0;
  let busy = false;
  let timer;

  function updateResend() {
    const seconds = Math.max(0, Math.ceil((resendAt - Date.now()) / 1000));
    $("resend").disabled = busy || seconds > 0;
    $("resend").textContent = seconds ? `Отправить снова через ${seconds} с` : "Отправить снова";
    clearTimeout(timer);
    if (seconds) timer = setTimeout(updateResend, 1000);
  }

  function setBusy(value) {
    busy = value;
    for (const button of document.querySelectorAll("#auth button[type=submit], #edit-email")) {
      button.disabled = value;
    }
    updateResend();
  }

  async function send(email) {
    setBusy(true);
    $("auth-status").textContent = "";
    try {
      const result = await api("/api/auth/request-code", {method: "POST", data: {email}});
      recipient = email;
      resendAt = Date.now() + result.retry_after * 1000;
      const minutes = Math.ceil(result.expires_in / 60);
      $("auth-help").textContent = `Код отправлен на ${recipient}. Он действует ${minutes} мин.`;
      $("welcome-title").hidden = true;
      $("code-title").hidden = false;
      $("email-form").hidden = true;
      $("code-form").hidden = false;
      code.value = "";
      code.removeAttribute("aria-invalid");
      paintCode();
      code.focus();
    } catch (error) {
      if (error.retryAfter) resendAt = Date.now() + error.retryAfter * 1000;
      $("auth-status").textContent = error.message + (
        error.retryAfter ? ` Повторите через ${error.retryAfter} с.` : ""
      );
    } finally {
      setBusy(false);
    }
  }

  $("email-form").addEventListener("submit", (event) => {
    event.preventDefault();
    send($("email").value.trim());
  });
  $("resend").addEventListener("click", () => send(recipient));
  $("edit-email").addEventListener("click", () => {
    $("code-form").hidden = true;
    $("email-form").hidden = false;
    $("code-title").hidden = true;
    $("welcome-title").hidden = false;
    $("auth-help").textContent = "Войдите в Vio Games, чтобы продолжить";
    $("auth-status").textContent = "";
    $("email").focus();
  });
  $("code-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    $("auth-status").textContent = "";
    setBusy(true);
    const data = {email: recipient, code: code.value};
    try {
      const session = await authLock(() => api("/api/auth/verify-code", {
        method: "POST",
        data,
      }));
      await showGames(session).catch(showConnectionError);
    } catch (error) {
      $("auth-status").textContent = error.message;
      if (error.status === 400) code.setAttribute("aria-invalid", "true");
      code.focus();
      code.select();
    } finally {
      setBusy(false);
    }
  });
}

function showConnectionError() {
  const message = "Не удалось подключиться. Обновите страницу и попробуйте снова.";
  if (!player && !$("login").hidden) {
    $("loading").hidden = true;
    $("auth").hidden = false;
    $("auth-status").textContent = message;
  } else {
    $("page-status").textContent = message;
  }
}

async function start() {
  if (!player) setupLogin();
  const session = await ensureSession();
  if (session) {
    await showGames(session);
  } else if (player) {
    signInAgain();
  } else {
    $("loading").hidden = true;
    $("auth").hidden = false;
  }
}

start().catch(showConnectionError);
