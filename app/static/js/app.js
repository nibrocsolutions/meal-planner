const state = {
  tab: "week",
  admin: location.pathname.indexOf("/admin") === 0,
  weekStart: null,
  week: null,
  recipes: [],
  spots: [],
  shopping: null,
  hideChecked: localStorage.getItem("hideChecked") === "1",
  reminders: null,
  ntfy: null,
  banner: "",
  bannerKind: "good",
  listening: false,
  speechStatus: "",
};

const COMPOUND_AND_ITEMS = [
  "mac and cheese",
  "macaroni and cheese",
  "salt and pepper",
  "oil and vinegar",
  "peanut butter and jelly",
  "sweet and sour sauce",
  "fish and chips",
];

let groceryRecognition = null;
let groceryTalkTimer = null;
let groceryCommitTimer = null;
let groceryRestartTimer = null;
let groceryWantListen = false;
let groceryTranscript = "";
let groceryInterim = "";
let groceryListenDeadline = 0;
let groceryRestartCount = 0;
let groceryFinishing = false;
let groceryRecorder = null;
let groceryRecordStream = null;
let groceryRecordChunks = [];
let groceryAudioContext = null;
let groceryRecordWatch = 0;
let groceryRecordHeard = false;
let groceryRecordSilentSince = 0;
const GROCERY_LISTEN_MS = 15000;
const GROCERY_COMMIT_PAUSE_MS = 1400;

const app = document.getElementById("app");
const overlay = document.getElementById("overlay");
const nav = document.getElementById("nav");

function mondayOf(date) {
  const copy = new Date(date);
  const day = (copy.getDay() + 6) % 7;
  copy.setDate(copy.getDate() - day);
  return isoDate(copy);
}

function isoDate(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function addDays(iso, days) {
  const date = new Date(`${iso}T12:00:00`);
  date.setDate(date.getDate() + days);
  return isoDate(date);
}

function prettyRange(start, end) {
  const a = new Date(`${start}T12:00:00`);
  const b = new Date(`${end}T12:00:00`);
  const opts = { month: "short", day: "numeric" };
  return `${a.toLocaleDateString(undefined, opts)} – ${b.toLocaleDateString(undefined, opts)}`;
}

async function readApiResponse(response) {
  if (response.status === 204) return null;
  const text = await response.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "";
    const plain = text.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 140);
    const blocked = /request blocked|could not be satisfied/i.test(plain);
    const failure = new Error(
      detail
        || (blocked ? "The recording could not be sent to the meal planner. Try Talk to add items again." : "")
        || plain
        || `Could not save that (${response.status}).`,
    );
    failure.status = response.status;
    throw failure;
  }
  return data;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  return readApiResponse(response);
}

function showBanner(message, kind = "good") {
  state.banner = message;
  state.bannerKind = kind;
  render();
}

function dismissBanner() {
  state.banner = "";
  render();
}

function confirmRemove() {
  return new Promise((resolve) => {
    document.getElementById("confirm-back")?.remove();
    const wrap = document.createElement("div");
    wrap.id = "confirm-back";
    wrap.className = "confirm-back";
    wrap.innerHTML = `
      <div class="confirm-dialog" role="alertdialog" aria-modal="true" aria-labelledby="confirm-remove-text">
        <p id="confirm-remove-text">Are you sure you want to remove this?</p>
        <div class="actions">
          <button type="button" class="secondary" id="confirm-cancel">Cancel</button>
          <button type="button" class="danger" id="confirm-remove">Remove</button>
        </div>
      </div>
    `;
    document.body.appendChild(wrap);
    const finish = (value) => {
      wrap.remove();
      resolve(value);
    };
    wrap.addEventListener("click", (event) => {
      if (event.target.id === "confirm-back") finish(false);
    });
    document.getElementById("confirm-cancel").onclick = () => finish(false);
    document.getElementById("confirm-remove").onclick = () => finish(true);
    document.getElementById("confirm-cancel").focus();
  });
}

function closeSheet() {
  overlay.innerHTML = "";
}

function openSheet(html) {
  overlay.innerHTML = `<div class="sheet-back" id="sheet-back"><div class="sheet">${html}</div></div>`;
  document.getElementById("sheet-back").addEventListener("click", (event) => {
    if (event.target.id === "sheet-back") closeSheet();
  });
}

function header(title, lede) {
  return `
    <div class="top">
      <div class="brand"><span class="mark"></span> Meal Planner</div>
      <button type="button" class="admin-link" id="admin-btn">${state.admin ? "Back" : "Admin"}</button>
    </div>
    <h1>${title}</h1>
    ${lede ? `<p class="lede">${lede}</p>` : ""}
    ${state.banner ? `<div class="banner ${state.bannerKind}"><span>${escapeHtml(state.banner)}</span><button type="button" class="banner-close" id="banner-close" aria-label="Dismiss message">×</button></div>` : ""}
  `;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function loadWeek() {
  if (!state.weekStart) state.weekStart = mondayOf(new Date());
  state.week = await api(`/api/week?start=${state.weekStart}&meal_type=dinner`);
}

async function loadRecipes() {
  state.recipes = await api("/api/recipes");
  state.spots = await api("/api/dinner-out");
}

async function loadShopping() {
  if (!state.weekStart) state.weekStart = mondayOf(new Date());
  state.shopping = await api(`/api/shopping?start=${state.weekStart}&meal_type=dinner`);
}

async function loadReminders() {
  state.reminders = await api("/api/reminders");
}

async function loadAdmin() {
  state.ntfy = await api("/api/admin/ntfy");
}

function bytesToBase64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

async function apiUploadAudio(path, blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const encoded = bytesToBase64(bytes);
  const uploadId = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  const size = 3000;
  const total = Math.max(1, Math.ceil(encoded.length / size));
  let result = { text: "" };
  for (let index = 0; index < total; index += 1) {
    result = await api("/api/speech/chunk", {
      method: "POST",
      body: JSON.stringify({
        upload_id: uploadId,
        index,
        total,
        chunk: encoded.slice(index * size, (index + 1) * size),
        content_type: blob.type || "application/octet-stream",
      }),
    });
  }
  return result;
}

function ingredientLines(ingredients) {
  return (ingredients || []).map((item) => `${item.amount || ""} ${item.name || ""}`.trim()).join("\n");
}

function speechRecognitionCtor() {
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function isAppleTouchDevice() {
  const ua = navigator.userAgent || "";
  return /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

function usesRecordedGroceryTalk() {
  return isAppleTouchDevice() && !!(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
}

function groceryRecorderMime() {
  const types = ["audio/mp4", "audio/aac", "audio/webm;codecs=opus", "audio/webm", "audio/ogg"];
  return types.find((type) => window.MediaRecorder?.isTypeSupported?.(type)) || "";
}

function groceryRecordingName(mime) {
  if (mime.includes("mp4") || mime.includes("aac") || mime.includes("m4a")) return "talk.mp4";
  if (mime.includes("ogg")) return "talk.ogg";
  if (mime.includes("wav")) return "talk.wav";
  return "talk.webm";
}

function parseSpokenGroceryItems(transcript) {
  return parseSpokenGroceryRequest(transcript).items;
}

function parseSpokenGroceryRequest(transcript) {
  let text = String(transcript || "").replace(/\s+/g, " ").trim();
  if (!text) return { items: [] };
  text = text.replace(/^(please\s+)?(can you\s+)?(add|get|buy|grab|pick up)\s+/i, "");
  text = text.replace(/\s+to (the )?(grocery |shopping )?list\.?$/i, "");
  text = text.replace(/[.?!]+$/g, "").trim();
  text = text.replace(/\s+as\s+items?$/i, "").trim();
  COMPOUND_AND_ITEMS.forEach((phrase, index) => {
    const token = `__compound_${index}__`;
    const pattern = new RegExp(phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "ig");
    text = text.replace(pattern, token);
  });
  const parts = text
    .split(/\s*(?:,|;|\n|\bthen\b|\balso\b|\bplus\b|\band\b)\s*/i)
    .map((part) => part.replace(/__compound_(\d+)__/gi, (_, index) => COMPOUND_AND_ITEMS[Number(index)] || "").trim())
    .map((part) => part.replace(/^and\s+/i, "").replace(/\s+as\s+items?$/i, "").trim())
    .filter(Boolean)
    .map((part) => part.slice(0, 200));
  const seen = new Set();
  const items = parts.filter((name) => {
    const key = name.toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  return { items };
}

function setSpeechStatus(message) {
  state.speechStatus = message || "";
  const slot = document.getElementById("talk-status");
  if (slot) {
    slot.hidden = !state.speechStatus;
    slot.textContent = state.speechStatus;
  }
}

async function addSpokenGroceryItems(transcript) {
  if (!state.shopping?.start) {
    state.shopping = await api(`/api/shopping?start=${state.weekStart || ""}&meal_type=dinner`);
  }
  const parsed = parseSpokenGroceryRequest(transcript);
  const names = parsed.items;
  if (!names.length) {
    throw new Error("I didn't catch an item name. Tap Talk to add items and try again.");
  }
  const weekStart = state.shopping.start;
  try {
    state.shopping = await api("/api/shopping/manual-batch", {
      method: "POST",
      body: JSON.stringify({ names, week_start: weekStart }),
    });
  } catch (error) {
    if (error.status !== 404 && error.status !== 405) throw error;
    for (const name of names) {
      state.shopping = await api("/api/shopping/manual", {
        method: "POST",
        body: JSON.stringify({ name, week_start: weekStart }),
      });
    }
  }
  state.listening = false;
  state.speechStatus = "";
  const added = names.length === 1 ? `Added ${names[0]}` : `Added ${names.join(", ")}`;
  showBanner(`${added}.`);
}

function updateTalkButton() {
  const button = document.getElementById("talk-add");
  if (!button) return;
  button.textContent = state.listening ? "Listening… tap to stop" : "Talk to add items";
  button.classList.toggle("listening", state.listening);
}

function clearGroceryTalkTimer() {
  if (groceryTalkTimer) {
    clearTimeout(groceryTalkTimer);
    groceryTalkTimer = null;
  }
}

function clearGroceryCommitTimer() {
  if (groceryCommitTimer) {
    clearTimeout(groceryCommitTimer);
    groceryCommitTimer = null;
  }
}

function clearGroceryRestartTimer() {
  if (groceryRestartTimer) {
    clearTimeout(groceryRestartTimer);
    groceryRestartTimer = null;
  }
}

function disposeGroceryRecognition() {
  const recognition = groceryRecognition;
  groceryRecognition = null;
  if (!recognition) return;
  recognition.onresult = null;
  recognition.onerror = null;
  recognition.onend = null;
  try {
    recognition.abort();
  } catch (error) {
    try {
      recognition.stop();
    } catch (stopError) {
      // The browser may already have closed this session.
    }
  }
}

function finishGroceryTalk(errorMessage) {
  if (groceryFinishing) return;
  groceryFinishing = true;
  groceryWantListen = false;
  state.listening = false;
  state.speechStatus = "";
  clearGroceryTalkTimer();
  clearGroceryCommitTimer();
  clearGroceryRestartTimer();
  disposeGroceryRecognition();
  updateTalkButton();
  setSpeechStatus("");
  const transcript = heardGroceryTranscript();
  groceryTranscript = "";
  groceryInterim = "";
  groceryFinishing = false;
  if (!transcript) {
    if (errorMessage) showBanner(errorMessage, "bad");
    else showBanner("I didn't hear anything. Tap Talk to add items and try again.", "bad");
    return;
  }
  addSpokenGroceryItems(transcript).catch((error) => showBanner(error.message, "bad"));
}

function heardGroceryTranscript() {
  return `${groceryTranscript} ${groceryInterim}`.replace(/\s+/g, " ").trim();
}

function scheduleGroceryCommit() {
  clearGroceryCommitTimer();
  groceryCommitTimer = setTimeout(() => {
    if (!heardGroceryTranscript()) return;
    groceryWantListen = false;
    try {
      groceryRecognition?.stop();
    } catch (error) {
      finishGroceryTalk();
      return;
    }
    setTimeout(() => {
      if (!groceryFinishing && heardGroceryTranscript()) finishGroceryTalk();
    }, 500);
  }, GROCERY_COMMIT_PAUSE_MS);
}

function startGroceryRecognitionSession() {
  disposeGroceryRecognition();
  const recognition = ensureGroceryRecognition();
  try {
    recognition.start();
    return true;
  } catch (error) {
    disposeGroceryRecognition();
    try {
      ensureGroceryRecognition().start();
      return true;
    } catch (retryError) {
      return false;
    }
  }
}

function restartGroceryTalk() {
  if (!groceryWantListen) return;
  if (Date.now() >= groceryListenDeadline || groceryRestartCount >= 8) {
    finishGroceryTalk(heardGroceryTranscript() ? "" : "I didn't hear anything. Tap Talk to add items and try again.");
    return;
  }
  groceryRestartCount += 1;
  clearGroceryRestartTimer();
  groceryRestartTimer = setTimeout(() => {
    if (!groceryWantListen) return;
    if (!startGroceryRecognitionSession()) {
      finishGroceryTalk("Tap Talk to add items again and speak right away.");
    }
  }, 220);
}

function ensureGroceryRecognition() {
  if (groceryRecognition) return groceryRecognition;
  const Ctor = speechRecognitionCtor();
  const recognition = new Ctor();
  recognition.lang = navigator.language || "en-US";
  recognition.interimResults = true;
  recognition.maxAlternatives = 1;
  recognition.continuous = true;
  recognition.onresult = (event) => {
    if (!groceryWantListen) return;
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i += 1) {
      const piece = event.results[i][0]?.transcript || "";
      if (event.results[i].isFinal) groceryTranscript = `${groceryTranscript} ${piece}`.trim();
      else interim += piece;
    }
    groceryInterim = interim;
    const heard = heardGroceryTranscript();
    setSpeechStatus(heard || "Listening… speak now. Tap to stop.");
    if (heard) scheduleGroceryCommit();
  };
  recognition.onerror = (event) => {
    const code = event.error || "";
    if (code === "aborted" || code === "no-speech") return;
    groceryWantListen = false;
    recognition._fatalError = code === "not-allowed" || code === "service-not-allowed"
      ? "Microphone permission is needed to talk-to-add grocery items."
      : code === "network"
        ? "Speech recognition needs a network connection in this browser."
        : "Could not hear that. Tap Talk to add items and try again.";
  };
  recognition.onend = () => {
    if (groceryFinishing) return;
    if (heardGroceryTranscript()) {
      finishGroceryTalk();
      return;
    }
    if (groceryWantListen) {
      setSpeechStatus("Listening… speak now. Tap to stop.");
      restartGroceryTalk();
      return;
    }
    finishGroceryTalk(recognition._fatalError || "");
  };
  groceryRecognition = recognition;
  return recognition;
}

function stopGroceryTalk() {
  groceryWantListen = false;
  clearGroceryCommitTimer();
  clearGroceryRestartTimer();
  try {
    groceryRecognition?.stop();
  } catch (error) {
    finishGroceryTalk();
    return;
  }
  setTimeout(() => {
    if (!groceryFinishing && !groceryWantListen && state.listening) finishGroceryTalk();
  }, 500);
}

function stopGroceryRecordWatch() {
  if (groceryRecordWatch) {
    cancelAnimationFrame(groceryRecordWatch);
    groceryRecordWatch = 0;
  }
  if (groceryAudioContext) {
    groceryAudioContext.close().catch(() => {});
    groceryAudioContext = null;
  }
}

function releaseGroceryRecording() {
  stopGroceryRecordWatch();
  if (groceryRecorder && groceryRecorder.state !== "inactive") {
    try {
      groceryRecorder.stop();
    } catch (error) {
      // The recorder may already have stopped.
    }
  }
  groceryRecorder = null;
  groceryRecordChunks = [];
  if (groceryRecordStream) {
    groceryRecordStream.getTracks().forEach((track) => track.stop());
    groceryRecordStream = null;
  }
}

function watchGroceryRecording(stream) {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return;
  const context = new AudioCtx();
  const source = context.createMediaStreamSource(stream);
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  source.connect(analyser);
  const data = new Uint8Array(analyser.fftSize);
  groceryAudioContext = context;
  groceryRecordHeard = false;
  groceryRecordSilentSince = 0;
  context.resume?.();
  const tick = () => {
    if (!groceryRecorder || groceryRecorder.state !== "recording") return;
    analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (const value of data) {
      const centered = (value - 128) / 128;
      sum += centered * centered;
    }
    const rms = Math.sqrt(sum / data.length);
    const now = Date.now();
    if (rms > 0.035) {
      groceryRecordHeard = true;
      groceryRecordSilentSince = 0;
    } else if (groceryRecordHeard) {
      if (!groceryRecordSilentSince) groceryRecordSilentSince = now;
      else if (now - groceryRecordSilentSince >= GROCERY_COMMIT_PAUSE_MS) {
        stopRecordedGroceryTalk();
        return;
      }
    }
    groceryRecordWatch = requestAnimationFrame(tick);
  };
  groceryRecordWatch = requestAnimationFrame(tick);
}

async function finishRecordedGroceryTalk(blob) {
  state.listening = false;
  groceryWantListen = false;
  clearGroceryTalkTimer();
  updateTalkButton();
  setSpeechStatus("Adding what I heard…");
  releaseGroceryRecording();
  if (!blob || !blob.size) {
    setSpeechStatus("");
    showBanner("I didn't hear anything. Tap Talk to add items and try again.", "bad");
    return;
  }
  try {
    const result = await apiUploadAudio("/api/speech/transcribe", blob);
    const transcript = String(result.text || "").trim();
    setSpeechStatus("");
    if (!transcript) {
      showBanner("I didn't hear anything. Tap Talk to add items and try again.", "bad");
      return;
    }
    await addSpokenGroceryItems(transcript);
  } catch (error) {
    setSpeechStatus("");
    showBanner(error.message, "bad");
  }
}

function stopRecordedGroceryTalk() {
  groceryWantListen = false;
  clearGroceryTalkTimer();
  stopGroceryRecordWatch();
  const recorder = groceryRecorder;
  if (!recorder || recorder.state === "inactive") {
    finishRecordedGroceryTalk(null);
    return;
  }
  recorder.onstop = () => {
    const mime = recorder.mimeType || groceryRecorderMime() || "audio/mp4";
    const blob = new Blob(groceryRecordChunks, { type: mime });
    finishRecordedGroceryTalk(blob);
  };
  try {
    recorder.stop();
  } catch (error) {
    finishRecordedGroceryTalk(null);
  }
}

async function startRecordedGroceryTalk() {
  if (!window.isSecureContext) {
    showBanner("Talk to add needs HTTPS or localhost so the phone can use the microphone.", "bad");
    return;
  }
  groceryWantListen = true;
  state.listening = true;
  updateTalkButton();
  setSpeechStatus("Listening… speak now. Tap to stop.");
  clearGroceryTalkTimer();
  groceryTalkTimer = setTimeout(() => {
    if (state.listening) stopRecordedGroceryTalk();
  }, GROCERY_LISTEN_MS);
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (!groceryWantListen) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    groceryRecordStream = stream;
    groceryRecordChunks = [];
    const mime = groceryRecorderMime();
    const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) groceryRecordChunks.push(event.data);
    };
    groceryRecorder = recorder;
    recorder.start(250);
    watchGroceryRecording(stream);
  } catch (error) {
    groceryWantListen = false;
    state.listening = false;
    clearGroceryTalkTimer();
    releaseGroceryRecording();
    updateTalkButton();
    setSpeechStatus("");
    const denied = error && (error.name === "NotAllowedError" || error.name === "SecurityError");
    showBanner(
      denied
        ? "Microphone permission is needed to talk-to-add grocery items."
        : "Could not start talk to add. Tap the button and try again.",
      "bad",
    );
  }
}

function startGroceryTalk() {
  if (state.listening && (groceryRecognition || groceryRecorder || groceryWantListen)) {
    if (usesRecordedGroceryTalk() || groceryRecorder) stopRecordedGroceryTalk();
    else stopGroceryTalk();
    return;
  }
  if (usesRecordedGroceryTalk()) {
    startRecordedGroceryTalk();
    return;
  }
  state.listening = false;
  groceryWantListen = false;
  disposeGroceryRecognition();
  if (!window.isSecureContext) {
    showBanner("Talk to add needs HTTPS or localhost so the phone can use the microphone.", "bad");
    return;
  }
  if (!speechRecognitionCtor()) {
    showBanner("This browser cannot turn speech into grocery items. Type the item instead.", "bad");
    return;
  }
  groceryWantListen = true;
  groceryTranscript = "";
  groceryInterim = "";
  groceryRestartCount = 0;
  groceryListenDeadline = Date.now() + GROCERY_LISTEN_MS;
  groceryFinishing = false;
  if (groceryRecognition) groceryRecognition._fatalError = "";
  state.listening = true;
  updateTalkButton();
  setSpeechStatus("Listening… speak now. Tap to stop.");
  clearGroceryTalkTimer();
  groceryTalkTimer = setTimeout(() => {
    if (!state.listening) return;
    stopGroceryTalk();
  }, GROCERY_LISTEN_MS);
  if (!startGroceryRecognitionSession()) {
    groceryWantListen = false;
    state.listening = false;
    updateTalkButton();
    setSpeechStatus("");
    showBanner("Could not start talk to add. Tap the button and try again.", "bad");
  }
}

function renderWeek() {
  const week = state.week;
  const days = (week?.days || []).map((day) => {
    const meal = day.meal;
    const today = day.date === isoDate(new Date()) ? " today" : "";
    return `
      <article class="card day${today}">
        <div class="day-label">${day.weekday} · ${day.date.slice(5)}</div>
        ${meal ? `${meal.plan_kind === "out" ? `<span class="badge">Dinner Out</span>` : ""}<div class="day-title">${escapeHtml(meal.title)}</div>${meal.plan_kind === "out" ? `<div class="muted">${escapeHtml(meal.dining_style || "takeout")}${meal.reservation_note ? ` · ${escapeHtml(meal.reservation_note)}` : ""}</div>` : ""}` : `<p class="empty">No dinner yet</p>`}
        <div class="actions">
          <button type="button" class="secondary" data-pick="${day.date}">${meal ? "Change" : "Add dinner"}</button>
          ${meal ? `<button type="button" class="secondary" data-move="${day.date}">Move / copy</button>` : ""}
          ${meal ? `<button type="button" class="danger" data-remove="${day.date}">Remove</button>` : ""}
        </div>
      </article>
    `;
  }).join("");
  app.innerHTML = `
    ${header("This week's dinners", "Plan dinners now. Breakfast and lunch can be added later.")}
    <div class="weekbar">
      <button type="button" id="prev-week" aria-label="Previous week">‹</button>
      <h1>${week ? prettyRange(week.start, week.end) : ""}</h1>
      <button type="button" id="next-week" aria-label="Next week">›</button>
    </div>
    <div class="today-link"><button type="button" id="this-week">This Week</button></div>
    <div class="stack week-grid" style="margin-top:12px">${days}</div>
    <div class="actions" style="margin-top:12px">
      <button type="button" class="secondary" id="clear-week">Clear this week</button>
    </div>
  `;
}

function renderShopping() {
  const list = state.shopping;
  const items = (list?.items || []).filter((item) => !(state.hideChecked && item.checked));
  const sections = {};
  items.forEach((item) => {
    (sections[item.section] ||= []).push(item);
  });
  let body = Object.entries(sections).map(([name, group]) => `
      <section class="card">
        <h2>${escapeHtml(name)}</h2>
        ${group.map(shopItemHtml).join("")}
      </section>
    `).join("");
  if (!items.length) body = `<p class="empty">Nothing on the list yet. Plan dinners or add an item.</p>`;

  app.innerHTML = `
    ${header("Grocery list", "One running list. Check off what you already have this week.")}
    <div class="weekbar">
      <button type="button" id="prev-week" aria-label="Previous week">‹</button>
      <h1>${list ? prettyRange(list.start, list.end) : ""}</h1>
      <button type="button" id="next-week" aria-label="Next week">›</button>
    </div>
    <div class="actions" style="margin-top:12px">
      <button type="button" class="secondary" id="toggle-checked">${state.hideChecked ? "Show checked" : "Hide checked"}</button>
      <button type="button" class="secondary" id="copy-list">Copy list</button>
      <button type="button" class="primary" id="send-list">Send list to phone</button>
    </div>
    <form id="manual-form" class="card stack" style="margin:12px 0">
      <label class="field">Add an item
        <input name="name" maxlength="200" placeholder="Paper towels" required>
      </label>
      <button class="secondary" type="submit">Add item</button>
      <button type="button" class="secondary${state.listening ? " listening" : ""}" id="talk-add">${state.listening ? "Listening… tap to stop" : "Talk to add items"}</button>
      <p id="talk-status" class="muted" ${state.speechStatus ? "" : "hidden"}>${escapeHtml(state.speechStatus)}</p>
    </form>
    <div class="stack">${body}</div>
  `;
}

function shopItemHtml(item) {
  return `
    <div class="shop-item${item.checked ? " checked" : ""}">
      <label class="shop-main">
        <input type="checkbox" data-check="${escapeHtml(item.key)}" ${item.checked ? "checked" : ""}>
        <span>
          <strong class="item-name">${escapeHtml(item.amount ? `${item.amount} ${item.name}` : item.name)}</strong>
          <div class="muted">${item.dinners?.length ? escapeHtml(item.dinners.join(", ")) : (item.manual ? "On the running list" : "")}</div>
        </span>
      </label>
      ${item.manual ? `<button type="button" class="danger" data-del-manual="${item.manual_id}">Remove</button>` : ""}
    </div>
  `;
}

function renderRecipes() {
  const cards = state.recipes.map((recipe) => `
    <article class="card recipe-card" data-recipe="${recipe.id}">
      ${recipe.image_url ? `<img src="${escapeHtml(recipe.image_url)}" alt="">` : `<div class="thumb">Recipe</div>`}
      <div>
        <strong>${escapeHtml(recipe.title)}</strong>
        <div class="muted">${escapeHtml(recipe.servings || recipe.source_name || "Saved recipe")}</div>
      </div>
    </article>
  `).join("");
  app.innerHTML = `
    ${header("Recipe library", "Save dinners you want to cook again.")}
    <div class="stack">
      <form id="search-form" class="card stack">
        <label class="field">Search recipes online
          <input name="q" placeholder="chicken, pasta, salmon" required>
        </label>
        <button class="primary" type="submit">Search</button>
      </form>
      <form id="import-form" class="card stack">
        <label class="field">Import from a recipe URL
          <input name="url" type="url" placeholder="https://" required>
        </label>
        <button class="secondary" type="submit">Import recipe</button>
      </form>
      <button type="button" class="secondary" id="new-recipe">Add a custom recipe</button>
      <div id="search-results" class="stack"></div>
      ${cards || `<p class="empty">No saved recipes yet.</p>`}
      <h2 style="margin-top:8px">Dinner Out</h2>
      <p class="lede">Saved restaurants and takeout spots. Assign one to any night from the Week tab.</p>
      <form id="spot-form" class="card stack">
        <label class="field">Spot name <input name="name" required placeholder="Chipotle"></label>
        <label class="field">Style
          <select name="dining_style">
            <option value="takeout">Takeout</option>
            <option value="dine-in">Dine-in</option>
            <option value="delivery">Delivery</option>
          </select>
        </label>
        <label class="field">Menu or order link <input name="menu_url" type="url" placeholder="https://"></label>
        <label class="field">Notes <input name="notes" placeholder="Usual order, parking, etc."></label>
        <button class="secondary" type="submit">Save spot</button>
      </form>
      ${(state.spots || []).map((spot) => `
        <article class="card">
          <strong>${escapeHtml(spot.name)}</strong>
          <div class="muted">${escapeHtml(spot.dining_style)}${spot.notes ? ` · ${escapeHtml(spot.notes)}` : ""}</div>
          ${spot.menu_url ? `<div><a href="${escapeHtml(spot.menu_url)}" target="_blank" rel="noopener">Menu / order</a></div>` : ""}
          <div class="actions">
            <button type="button" class="danger" data-del-spot="${spot.id}">Delete</button>
          </div>
        </article>
      `).join("") || `<p class="empty">No saved Dinner Out spots yet.</p>`}
    </div>
  `;
}

function renderReminders() {
  const prefs = state.reminders?.prefs || {};
  const ntfy = state.reminders?.ntfy || {};
  const custom = (state.reminders?.custom || []).map((item) => `
    <article class="card">
      <strong>${escapeHtml(item.title)}</strong>
      <div class="muted">${escapeHtml(item.note || "")}</div>
      <div class="muted">${escapeHtml(item.schedule_kind)}${item.time_local ? ` · ${item.time_local}` : ""}${item.once_at ? ` · ${item.once_at}` : ""}</div>
      <div class="actions">
        <button type="button" class="secondary" data-toggle-reminder="${item.id}" data-enabled="${item.enabled ? "0" : "1"}">${item.enabled ? "Turn off" : "Turn on"}</button>
        <button type="button" class="danger" data-del-reminder="${item.id}">Delete</button>
      </div>
    </article>
  `).join("");
  app.innerHTML = `
    ${header("Reminders", ntfy.enabled ? `Sending to ${ntfy.topic || "your topic"}` : "Turn on ntfy in Admin to send phone alerts.")}
    <section class="card stack">
      <label class="toggle">Daily dinner reminder
        <input type="checkbox" id="dinner-enabled" ${prefs.dinner_enabled ? "checked" : ""}>
      </label>
      <label class="field">Time
        <input type="time" id="dinner-time" value="${prefs.dinner_time || "16:00"}">
      </label>
      <label class="toggle">Weekly shopping / planning reminder
        <input type="checkbox" id="weekly-enabled" ${prefs.weekly_enabled ? "checked" : ""}>
      </label>
      <label class="field">Day
        <select id="weekly-day">
          ${["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"].map((name, index) =>
            `<option value="${index}" ${Number(prefs.weekly_weekday) === index ? "selected" : ""}>${name}</option>`
          ).join("")}
        </select>
      </label>
      <label class="field">Time
        <input type="time" id="weekly-time" value="${prefs.weekly_time || "09:00"}">
      </label>
      <button type="button" class="primary" id="save-prefs">Save reminder times</button>
    </section>
    <form id="custom-form" class="card stack" style="margin-top:12px">
      <h2>Custom reminder</h2>
      <label class="field">Title <input name="title" required placeholder="Thaw chicken for Tuesday dinner"></label>
      <label class="field">Note <input name="note" placeholder="Optional"></label>
      <label class="field">Schedule
        <select name="schedule_kind">
          <option value="once">Once</option>
          <option value="daily">Daily</option>
          <option value="weekly">Weekly</option>
        </select>
      </label>
      <label class="field">Date and time <input type="datetime-local" name="once_at"></label>
      <label class="field">Time <input type="time" name="time_local" value="09:00"></label>
      <label class="field">Weekday
        <select name="weekday">
          ${["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"].map((name, index) =>
            `<option value="${index}">${name}</option>`
          ).join("")}
        </select>
      </label>
      <label class="field">Priority
        <select name="priority">
          <option value="3">Default</option>
          <option value="4">High</option>
          <option value="5">Urgent</option>
          <option value="2">Low</option>
        </select>
      </label>
      <button class="secondary" type="submit">Add reminder</button>
    </form>
    <div class="stack" style="margin-top:12px">${custom || `<p class="empty">No custom reminders yet.</p>`}</div>
  `;
}

function renderAdmin() {
  const ntfy = state.ntfy || {};
  app.innerHTML = `
    ${header("Admin", "ntfy phone alerts.")}
    <form id="ntfy-form" class="card stack">
      <h2>ntfy</h2>
      <label class="toggle">Enable phone reminders
        <input type="checkbox" name="enabled" ${ntfy.enabled ? "checked" : ""}>
      </label>
      <label class="field">Server URL
        <input name="server_url" value="${escapeHtml(ntfy.server_url || "https://ntfy.sh")}" required>
      </label>
      <label class="field">Topic
        <input name="topic" value="${escapeHtml(ntfy.topic || "")}" placeholder="meal-planner-home">
      </label>
      <label class="field">Optional token
        <input name="token" type="password" placeholder="${ntfy.token_set ? "Token saved — leave blank to keep it" : "Bearer token"}">
      </label>
      <label class="field">Timezone
        <input name="timezone" value="${escapeHtml(ntfy.timezone || "America/New_York")}">
      </label>
      <button class="primary" type="submit">Save ntfy settings</button>
      <button class="secondary" type="button" id="test-ntfy">Send Test Notification</button>
    </form>
  `;
}

function render() {
  nav.hidden = state.admin;
  nav.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("on", button.dataset.tab === state.tab);
  });
  if (state.admin) renderAdmin();
  else if (state.tab === "week") renderWeek();
  else if (state.tab === "shopping") renderShopping();
  else if (state.tab === "recipes") renderRecipes();
  else renderReminders();
  bind();
}

function bind() {
  document.getElementById("banner-close")?.addEventListener("click", () => dismissBanner());
  document.getElementById("admin-btn")?.addEventListener("click", () => {
    if (state.admin) {
      history.pushState({}, "", "/");
      state.admin = false;
      refresh();
    } else {
      history.pushState({}, "", "/admin");
      state.admin = true;
      refresh();
    }
  });
  document.getElementById("prev-week")?.addEventListener("click", () => {
    state.weekStart = addDays(state.weekStart, -7);
    refresh();
  });
  document.getElementById("next-week")?.addEventListener("click", () => {
    state.weekStart = addDays(state.weekStart, 7);
    refresh();
  });
  document.getElementById("this-week")?.addEventListener("click", () => {
    state.weekStart = mondayOf(new Date());
    refresh();
  });
  document.getElementById("clear-week")?.addEventListener("click", async () => {
    if (!(await confirmRemove())) return;
    await api(`/api/week?start=${state.weekStart}&meal_type=dinner`, { method: "DELETE" });
    await refresh();
  });
  app.querySelectorAll("[data-pick]").forEach((button) => {
    button.addEventListener("click", () => openPickSheet(button.dataset.pick));
  });
  app.querySelectorAll("[data-remove]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!(await confirmRemove())) return;
      await api(`/api/week/${button.dataset.remove}?meal_type=dinner`, { method: "DELETE" });
      await refresh();
    });
  });
  app.querySelectorAll("[data-move]").forEach((button) => {
    button.addEventListener("click", () => openMoveSheet(button.dataset.move));
  });
  document.getElementById("toggle-checked")?.addEventListener("click", () => {
    state.hideChecked = !state.hideChecked;
    localStorage.setItem("hideChecked", state.hideChecked ? "1" : "0");
    render();
  });
  document.getElementById("copy-list")?.addEventListener("click", async () => {
    await navigator.clipboard.writeText(state.shopping?.copy_text || "");
    showBanner("Grocery list copied.");
  });
  document.getElementById("send-list")?.addEventListener("click", async () => {
    try {
      await api(`/api/shopping/send-ntfy?start=${state.weekStart}&meal_type=dinner`, { method: "POST" });
      showBanner("Grocery list sent to your phone.");
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
  app.querySelectorAll("[data-check]").forEach((input) => {
    input.addEventListener("change", async () => {
      state.shopping = await api("/api/shopping/check", {
        method: "PUT",
        body: JSON.stringify({
          week_start: state.shopping.start,
          item_key: input.dataset.check,
          checked: input.checked,
        }),
      });
      render();
    });
  });
  document.getElementById("manual-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = new FormData(event.target).get("name");
    state.shopping = await api("/api/shopping/manual", {
      method: "POST",
      body: JSON.stringify({ name, week_start: state.shopping.start }),
    });
    render();
  });
  document.getElementById("talk-add")?.addEventListener("click", () => startGroceryTalk());
  app.querySelectorAll("[data-del-manual]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!(await confirmRemove())) return;
      try {
        state.shopping = await api(`/api/shopping/manual/${button.dataset.delManual}?start=${state.shopping.start}`, { method: "DELETE" });
        state.listening = false;
        groceryWantListen = false;
        groceryTranscript = "";
        groceryInterim = "";
        disposeGroceryRecognition();
        releaseGroceryRecording();
        render();
      } catch (error) {
        showBanner(error.message, "bad");
      }
    });
  });
  document.getElementById("search-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const q = new FormData(event.target).get("q");
    try {
      const data = await api(`/api/recipes/search?q=${encodeURIComponent(q)}`);
      const box = document.getElementById("search-results");
      box.innerHTML = data.results.map((recipe, index) => `
        <article class="card recipe-card">
          ${recipe.image_url ? `<img src="${escapeHtml(recipe.image_url)}" alt="">` : `<div class="thumb">Online</div>`}
          <div>
            <strong>${escapeHtml(recipe.title)}</strong>
            <div class="actions">
              <button type="button" class="secondary" data-save-online="${index}">Save</button>
            </div>
          </div>
        </article>
      `).join("") || `<p class="empty">No online recipes matched.</p>`;
      box.querySelectorAll("[data-save-online]").forEach((button) => {
        button.addEventListener("click", async () => {
          await api("/api/recipes", { method: "POST", body: JSON.stringify(data.results[Number(button.dataset.saveOnline)]) });
          showBanner("Recipe saved to the library.");
          await refresh();
        });
      });
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
  document.getElementById("import-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = new FormData(event.target).get("url");
    try {
      const recipe = await api("/api/recipes/import", { method: "POST", body: JSON.stringify({ url }) });
      await api("/api/recipes", { method: "POST", body: JSON.stringify(recipe) });
      showBanner("Imported recipe saved.");
      await refresh();
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
  document.getElementById("new-recipe")?.addEventListener("click", () => openRecipeSheet());
  document.getElementById("spot-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    try {
      await api("/api/dinner-out", {
        method: "POST",
        body: JSON.stringify({
          name: form.get("name"),
          dining_style: form.get("dining_style"),
          menu_url: form.get("menu_url") || null,
          notes: form.get("notes") || null,
        }),
      });
      showBanner("Dinner Out spot saved.");
      await refresh();
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
  app.querySelectorAll("[data-del-spot]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!(await confirmRemove())) return;
      await api(`/api/dinner-out/${button.dataset.delSpot}`, { method: "DELETE" });
      await refresh();
    });
  });
  app.querySelectorAll("[data-recipe]").forEach((card) => {
    card.addEventListener("click", () => {
      const recipe = state.recipes.find((item) => String(item.id) === card.dataset.recipe);
      if (recipe) openRecipeSheet(recipe);
    });
  });
  document.getElementById("save-prefs")?.addEventListener("click", async () => {
    await api("/api/reminders/prefs", {
      method: "PUT",
      body: JSON.stringify({
        dinner_enabled: document.getElementById("dinner-enabled").checked,
        dinner_time: document.getElementById("dinner-time").value,
        weekly_enabled: document.getElementById("weekly-enabled").checked,
        weekly_weekday: Number(document.getElementById("weekly-day").value),
        weekly_time: document.getElementById("weekly-time").value,
      }),
    });
    showBanner("Reminder times saved.");
    await refresh();
  });
  document.getElementById("custom-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    try {
      await api("/api/reminders/custom", {
        method: "POST",
        body: JSON.stringify({
          title: form.get("title"),
          note: form.get("note"),
          schedule_kind: form.get("schedule_kind"),
          once_at: form.get("once_at") || null,
          time_local: form.get("time_local"),
          weekday: Number(form.get("weekday")),
          priority: Number(form.get("priority")),
        }),
      });
      await refresh();
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
  app.querySelectorAll("[data-toggle-reminder]").forEach((button) => {
    button.addEventListener("click", async () => {
      await api(`/api/reminders/custom/${button.dataset.toggleReminder}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: button.dataset.enabled === "1" }),
      });
      await refresh();
    });
  });
  app.querySelectorAll("[data-del-reminder]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!(await confirmRemove())) return;
      await api(`/api/reminders/custom/${button.dataset.delReminder}`, { method: "DELETE" });
      await refresh();
    });
  });
  document.getElementById("ntfy-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    try {
      state.ntfy = await api("/api/admin/ntfy", {
        method: "PUT",
        body: JSON.stringify({
          server_url: form.get("server_url"),
          topic: form.get("topic"),
          token: form.get("token") || null,
          timezone: form.get("timezone"),
          enabled: form.get("enabled") === "on",
        }),
      });
      showBanner("ntfy settings saved.");
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
  document.getElementById("test-ntfy")?.addEventListener("click", async () => {
    try {
      const result = await api("/api/admin/ntfy/test", { method: "POST" });
      showBanner(result.detail || "Test notification sent.");
    } catch (error) {
      showBanner(error.message, "bad");
    }
  });
}

async function openPickSheet(day) {
  await loadRecipes();
  openSheet(`
    <h2>Dinner for ${day}</h2>
    <div class="stack">
      <h2>Saved recipes</h2>
      ${state.recipes.map((recipe) => `<button type="button" class="secondary" data-assign-recipe="${recipe.id}">${escapeHtml(recipe.title)}</button>`).join("")}
      <form id="quick-form" class="stack">
        <label class="field">Quick dinner name
          <input name="title" placeholder="Leftovers" required>
        </label>
        <button class="primary" type="submit">Save dinner</button>
      </form>
      <h2>Dinner Out</h2>
      ${(state.spots || []).map((spot) => `<button type="button" class="secondary" data-assign-spot="${spot.id}">${escapeHtml(spot.name)} · ${escapeHtml(spot.dining_style)}</button>`).join("") || `<p class="empty">No saved spots yet.</p>`}
      <form id="out-form" class="stack">
        <label class="field">One-off restaurant or takeout
          <input name="title" placeholder="Chipotle" required>
        </label>
        <label class="field">Style
          <select name="dining_style">
            <option value="takeout">Takeout</option>
            <option value="dine-in">Dine-in</option>
            <option value="delivery">Delivery</option>
          </select>
        </label>
        <label class="field">Time or pickup note
          <input name="reservation_note" placeholder="Pickup at 6:30">
        </label>
        <label class="field">Menu or website
          <input name="menu_url" type="url" placeholder="https://">
        </label>
        <label class="toggle">Save this spot for later
          <input type="checkbox" name="save_spot">
        </label>
        <button class="primary" type="submit">Save Dinner Out</button>
      </form>
      <form id="sheet-search" class="stack">
        <label class="field">Search online
          <input name="q" placeholder="tacos" required>
        </label>
        <button class="secondary" type="submit">Search</button>
      </form>
      <div id="sheet-results" class="stack"></div>
      <button type="button" class="secondary" id="close-sheet">Close</button>
    </div>
  `);
  document.getElementById("close-sheet").onclick = closeSheet;
  overlay.querySelectorAll("[data-assign-recipe]").forEach((button) => {
    button.addEventListener("click", async () => {
      await api(`/api/week/${day}`, {
        method: "PUT",
        body: JSON.stringify({ meal_type: "dinner", recipe_id: Number(button.dataset.assignRecipe) }),
      });
      closeSheet();
      await refresh();
    });
  });
  document.getElementById("quick-form").onsubmit = async (event) => {
    event.preventDefault();
    const title = new FormData(event.target).get("title");
    await api(`/api/week/${day}`, {
      method: "PUT",
      body: JSON.stringify({ meal_type: "dinner", title, save_recipe: true }),
    });
    closeSheet();
    await refresh();
  };
  overlay.querySelectorAll("[data-assign-spot]").forEach((button) => {
    button.addEventListener("click", async () => {
      const spot = state.spots.find((item) => String(item.id) === button.dataset.assignSpot);
      await api(`/api/week/${day}`, {
        method: "PUT",
        body: JSON.stringify({
          meal_type: "dinner",
          plan_kind: "out",
          spot_id: Number(button.dataset.assignSpot),
          title: spot?.name,
          dining_style: spot?.dining_style,
          menu_url: spot?.menu_url,
          notes: spot?.notes,
        }),
      });
      closeSheet();
      await refresh();
    });
  });
  document.getElementById("out-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    await api(`/api/week/${day}`, {
      method: "PUT",
      body: JSON.stringify({
        meal_type: "dinner",
        plan_kind: "out",
        title: form.get("title"),
        dining_style: form.get("dining_style"),
        reservation_note: form.get("reservation_note") || null,
        menu_url: form.get("menu_url") || null,
        save_spot: form.get("save_spot") === "on",
      }),
    });
    closeSheet();
    await refresh();
  };
  document.getElementById("sheet-search").onsubmit = async (event) => {
    event.preventDefault();
    const q = new FormData(event.target).get("q");
    const data = await api(`/api/recipes/search?q=${encodeURIComponent(q)}`);
    const box = document.getElementById("sheet-results");
    box.innerHTML = data.results.map((recipe, index) =>
      `<button type="button" class="secondary" data-online="${index}">${escapeHtml(recipe.title)}</button>`
    ).join("") || `<p class="empty">No matches.</p>`;
    box.querySelectorAll("[data-online]").forEach((button) => {
      button.addEventListener("click", async () => {
        await api(`/api/week/${day}/from-online`, {
          method: "POST",
          body: JSON.stringify({ meal_type: "dinner", recipe: data.results[Number(button.dataset.online)] }),
        });
        closeSheet();
        await refresh();
      });
    });
  };
}

function openMoveSheet(day) {
  const options = (state.week?.days || []).map((item) => `<option value="${item.date}">${item.weekday}</option>`).join("");
  openSheet(`
    <h2>Move or copy dinner</h2>
    <label class="field">To
      <select id="move-to">${options}</select>
    </label>
    <div class="actions" style="margin-top:12px">
      <button type="button" class="primary" id="do-move">Move</button>
      <button type="button" class="secondary" id="do-copy">Copy</button>
      <button type="button" class="secondary" id="close-sheet">Close</button>
    </div>
  `);
  document.getElementById("close-sheet").onclick = closeSheet;
  document.getElementById("do-move").onclick = async () => {
    await api(`/api/week/${day}/move`, {
      method: "POST",
      body: JSON.stringify({ to_date: document.getElementById("move-to").value, meal_type: "dinner", copy: false }),
    });
    closeSheet();
    await refresh();
  };
  document.getElementById("do-copy").onclick = async () => {
    await api(`/api/week/${day}/move`, {
      method: "POST",
      body: JSON.stringify({ to_date: document.getElementById("move-to").value, meal_type: "dinner", copy: true }),
    });
    closeSheet();
    await refresh();
  };
}

function openRecipeSheet(recipe) {
  const ingredients = ingredientLines(recipe?.ingredients);
  openSheet(`
    <h2>${recipe ? "Edit recipe" : "New recipe"}</h2>
    <form id="recipe-form" class="stack">
      <label class="field">Title <input name="title" required value="${escapeHtml(recipe?.title || "")}"></label>
      <label class="field">Servings <input name="servings" value="${escapeHtml(recipe?.servings || "")}"></label>
      <label class="field">Ingredients, one per line
        <textarea name="ingredients">${escapeHtml(ingredients)}</textarea>
      </label>
      <label class="field">Instructions <textarea name="instructions">${escapeHtml(recipe?.instructions || "")}</textarea></label>
      <label class="field">Notes <textarea name="notes">${escapeHtml(recipe?.notes || "")}</textarea></label>
      <button class="primary" type="submit">Save recipe</button>
      ${recipe ? `<button class="danger" type="button" id="delete-recipe">Delete recipe</button>` : ""}
      <button class="secondary" type="button" id="close-sheet">Close</button>
    </form>
  `);
  document.getElementById("close-sheet").onclick = closeSheet;
  document.getElementById("recipe-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    const ingredients = String(form.get("ingredients") || "").split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
      const match = line.match(/^(\d[^A-Za-z]*\s*[A-Za-z]+)?\s*(.*)$/);
      return { amount: match && match[1] ? match[1].trim() : "", name: (match && match[2]) || line };
    });
    const payload = {
      title: form.get("title"),
      servings: form.get("servings"),
      instructions: form.get("instructions"),
      notes: form.get("notes"),
      ingredients,
    };
    if (recipe) await api(`/api/recipes/${recipe.id}`, { method: "PATCH", body: JSON.stringify(payload) });
    else await api("/api/recipes", { method: "POST", body: JSON.stringify(payload) });
    closeSheet();
    await refresh();
  };
  document.getElementById("delete-recipe")?.addEventListener("click", async () => {
    if (!(await confirmRemove())) return;
    await api(`/api/recipes/${recipe.id}`, { method: "DELETE" });
    closeSheet();
    await refresh();
  });
}

async function refresh() {
  state.banner = state.banner;
  try {
    if (state.admin) await loadAdmin();
    else if (state.tab === "week") await loadWeek();
    else if (state.tab === "shopping") await loadShopping();
    else if (state.tab === "recipes") await loadRecipes();
    else await loadReminders();
    render();
    app.scrollTop = 0;
  } catch (error) {
    app.innerHTML = `${header("Meal Planner")}<p class="banner bad">${escapeHtml(error.message)}</p>`;
    bind();
  }
}

nav.querySelectorAll("button").forEach((button) => {
  button.addEventListener("click", () => {
    state.tab = button.dataset.tab;
    state.banner = "";
    refresh();
  });
});

window.addEventListener("popstate", () => {
  state.admin = location.pathname.indexOf("/admin") === 0;
  refresh();
});

state.weekStart = mondayOf(new Date());
refresh();
