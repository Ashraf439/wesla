"use strict";
const $ = id => document.getElementById(id);
const make = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const notice = text => { $("status").textContent = text; };
function button(label, action, cls) {
  const b = make("button", label, cls);
  b.type = "button";
  b.onclick = () => Promise.resolve().then(action).catch(e => notice(e.message));
  return b;
}
const glyphs = {
  microphone: '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/>',
  speaker: '<path d="M3 9h4l5-5v16l-5-5H3zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  like: '<path d="M3 10h4v11H3zM7 11l5-8c3 0 3 3 2 6h5c2 0 2 2 2 3l-2 7c0 1-1 2-3 2h-5l-4-2z"/>',
  dislike: '<g transform="rotate(180 12 12)"><path d="M3 10h4v11H3zM7 11l5-8c3 0 3 3 2 6h5c2 0 2 2 2 3l-2 7c0 1-1 2-3 2h-5l-4-2z"/></g>',
  share: '<path d="m14 4 7 6-7 6v-4c-5 0-8 2-11 6 1-8 5-11 11-11z"/>',
  sources: '<path d="M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1Zm0 0v14"/>',
  picker: '<path d="m3 7 6-3 6 3-6 3zM3 11l6 3 6-3M3 15l6 3 6-3m1-3 3 3 3-3"/>'
};
function icon(control, label, name) {
  control.classList.add("icon-button");
  control.title = label;
  control.setAttribute("aria-label", label);
  control.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + glyphs[name] + '</svg>';
  return control;
}
icon($("download"), "Download chat", "download");
let chats;
try { chats = JSON.parse(localStorage.getItem("wesla.chats")) || []; } catch { chats = []; }
let current = chats[0] || fresh(), busy = false;
const canSpeak = Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
const mic = $("microphone"), draft = $("question"), spokenReplies = $("spoken-replies");
let listening = null, speaking = null, playbackControl = null;
icon(mic, "Dictate message (Ctrl+M)", "microphone");
spokenReplies.disabled = !canSpeak;
spokenReplies.checked = false;
$("spell-setting").checked = localStorage.getItem("wesla.spelling") !== "off";
$("spell-setting").onchange = e => {
  try { localStorage.setItem("wesla.spelling", e.target.checked ? "on" : "off"); } catch {}
  notice(e.target.checked ? "WESLA corrects clear typos as you type and dictate." : "Spelling correction is off.");
};
spokenReplies.onchange = () => {
  if (!spokenReplies.checked) stopSpeaking();

};

function stopSpeaking() {
  if (!speaking) return;
  speaking = null;
  window.speechSynthesis.cancel();
  if (playbackControl) icon(playbackControl, "Read aloud", "speaker");
  playbackControl = null;
}

function readReply(message, control) {
  const wasPlaying = speaking?.message === message;
  stopSpeaking();
  if (wasPlaying || !canSpeak) return;
  endDictation();
  const utterance = new SpeechSynthesisUtterance(message.text);
  speaking = {message, utterance};
  playbackControl = control;
  if (control) icon(control, "Stop reading", "stop");
  const finish = () => {
    if (speaking?.utterance !== utterance) return;
    speaking = null;
    if (playbackControl) icon(playbackControl, "Read aloud", "speaker");
    playbackControl = null;
  };
  utterance.onend = finish;
  utterance.onerror = () => {
    if (speaking?.utterance === utterance) notice("Voice playback is unavailable. Try reading the reply aloud again.");
    finish();
  };
  window.speechSynthesis.speak(utterance);
}

// ---------- dictation ----------
// Live: the page sends the microphone to WESLA every half second (16 kHz samples) and the words appear as
// they are spoken: Whisper on this computer writes them (/api/speech), a fast model while you speak and an
// accurate one once you pause. Without AudioWorklet, or a WESLA without faster-whisper, a clip is recorded
// and sent when you finish (/api/transcribe).
let transcribing = false;
const MAX_RECORDING_S = 120;
const KEEP_KEY = "wesla.spelling.keep", SPELL_KEY = "wesla.spelling";
const keptWords = () => { try { return JSON.parse(localStorage.getItem(KEEP_KEY) || "[]"); } catch { return []; } };
function keepWord(word) {
  const list = [...new Set([...keptWords(), word.toLowerCase()])].slice(-400);
  try { localStorage.setItem(KEEP_KEY, JSON.stringify(list)); } catch {}
}
const spellingOn = () => localStorage.getItem(SPELL_KEY) !== "off";
const layer = $("dictation");
const WORKLET = "class Tap extends AudioWorkletProcessor{process(i){const c=i[0]&&i[0][0];if(c)this.port.postMessage(c.slice(0));return true}}registerProcessor('wesla-tap',Tap);";

function endDictation(abort = true) {
  if (!listening) return;
  const session = listening;
  if (abort) session.discard = true;
  if (session.kind === "live") finishLive(session);
  else if (session.recorder.state !== "inactive") session.recorder.stop();
  else finishRecording(session);
}

function micIdle() {
  draft.readOnly = false;
  mic.classList.remove("recording", "transcribing", "live");
  mic.style.removeProperty("--level");
  icon(mic, "Dictate message (Ctrl+M)", "microphone");
  mic.setAttribute("aria-pressed", "false");
  mic.disabled = busy;
}

function micError(error) {
  const messages = {
    NotAllowedError: "Microphone access is blocked. Click the lock or camera icon in the address bar, allow the microphone for this site, then try again.",
    NotFoundError: "No microphone was found. Connect one, or check Windows Settings > System > Sound > Input.",
    NotReadableError: "Another app is using the microphone. Close it and try again.",
  };
  notice(messages[error.name] || "Could not start the microphone: " + error.message);
}

async function startDictation() {
  if (!navigator.mediaDevices?.getUserMedia) {
    notice("This browser can't record audio. Use a current Chrome, Edge or Firefox.");
    return;
  }
  stopSpeaking();
  let stream;
  try {
    // the browser's own noise suppression and automatic gain help soft voices; WESLA raises the level again
    stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
  } catch (error) { micError(error); return; }
  if (window.AudioWorkletNode && await startLive(stream)) return;
  if (typeof MediaRecorder === "undefined") { stream.getTracks().forEach(t => t.stop()); notice("This browser can't record audio. Use a current Chrome, Edge or Firefox."); return; }
  startRecording(stream);
}

// ---- live ----
function downsampler(rate) {
  // average each 1/16000 s of samples: a simple low-pass, so 48 kHz speech doesn't alias
  const step = rate / 16000;
  let carry = new Float32Array(0), pos = 0;
  return input => {
    const data = new Float32Array(carry.length + input.length);
    data.set(carry); data.set(input, carry.length);
    const out = [];
    while (pos + step <= data.length) {
      const from = Math.floor(pos), to = Math.max(from + 1, Math.floor(pos + step));
      let sum = 0;
      for (let k = from; k < to; k++) sum += data[k];
      out.push(sum / (to - from));
      pos += step;
    }
    const used = Math.floor(pos);
    carry = data.slice(used);
    pos -= used;
    return out;
  };
}

async function startLive(stream) {
  let started;
  try { started = await (await api("speech/start", {})).json(); }
  catch { return false; }                         // WESLA can't do live dictation: record a clip instead
  let audio;
  try {
    audio = new AudioContext();
    await audio.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], {type: "application/javascript"})));
  } catch { audio?.close(); return false; }
  const source = audio.createMediaStreamSource(stream);
  const tap = new AudioWorkletNode(audio, "wesla-tap");
  const silent = audio.createGain();
  silent.gain.value = 0;                          // the graph must reach the speakers to run, but stays silent
  source.connect(tap).connect(silent).connect(audio.destination);
  const session = {kind: "live", id: started.id, stream, audio, pending: [], pendingSize: 0, sending: null,
    start: performance.now(), prefix: draft.value, loudest: 0, level: 0, nodes: [], view: {phrases: [], interim: ""}};
  const down = downsampler(audio.sampleRate);
  tap.port.onmessage = event => {
    const samples = down(event.data);
    if (!samples.length) return;
    let sum = 0;
    for (const v of samples) { sum += v * v; if (Math.abs(v) > session.loudest) session.loudest = Math.abs(v); }
    session.level = session.level * 0.7 + Math.sqrt(sum / samples.length) * 0.3;
    session.pending.push(samples);
    session.pendingSize += samples.length;
  };
  listening = session;
  draft.readOnly = true;
  $("composer").classList.add("dictating");
  layer.replaceChildren();
  renderDictation(session);
  mic.classList.add("recording", "live");
  icon(mic, "Finish dictation (Enter or Ctrl+M)", "stop");
  mic.setAttribute("aria-pressed", "true");
  session.timer = setInterval(() => {
    mic.style.setProperty("--level", Math.min(1, session.level * 14).toFixed(3));
    sendAudio(session);
    const seconds = Math.floor((performance.now() - session.start) / 1000);
    if (seconds >= 2 && session.loudest < 0.001)
      notice("No sound is reaching WESLA: this microphone is blocked or muted. The Claude app's browser pane blocks microphones, so open http://127.0.0.1:7860 in Chrome or Edge to dictate.");
    else if (!session.view.phrases.length && !session.view.interim)
      notice("Listening… speak now. Enter or Ctrl+M to finish, Esc to cancel.");
    else notice("Listening… Enter or Ctrl+M to finish, Esc to cancel.");
  }, 120);
  return true;
}

function takePending(session) {
  const pcm = new Int16Array(session.pendingSize);
  let at = 0;
  for (const part of session.pending) for (const v of part) pcm[at++] = Math.max(-1, Math.min(1, v)) * 32767;
  session.pending = []; session.pendingSize = 0;
  return pcm;
}

function sendAudio(session, force = false) {
  if (session.sending) return session.sending;
  if (!force && (session.pendingSize < 16000 * 0.45 || performance.now() - (session.sentAt || 0) < 400)) return null;
  if (!session.pendingSize) return null;
  const pcm = takePending(session);
  session.sentAt = performance.now();
  const headers = {"Content-Type": "application/octet-stream", "X-Wesla-Keep": keptWords().join(",")};
  if (!spellingOn()) headers["X-Wesla-Spelling"] = "off";
  session.sending = fetch("/api/speech/" + session.id + "/audio", {method: "POST", headers, body: pcm.buffer})
    .then(async r => {
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw Error(typeof data.detail === "string" ? data.detail : "Dictation failed (" + r.status + ").");
      if (listening === session && !session.discard) { session.view = data; renderDictation(session); }
    })
    .catch(error => {
      if (listening !== session) return;
      if (session.ending) throw error;            // finishing: finishLive says what went wrong
      notice(error.message); endDictation(true);
    })
    .finally(() => { session.sending = null; });
  return session.sending;
}

// The words over the message box: each new word fades in from a blur, words still being heard are lighter,
// and a word changes in place when the accurate model writes the phrase again.
function renderDictation(session, finalText) {
  const words = [];
  const phrases = finalText != null ? [finalText] : session.view.phrases || [];
  for (const w of phrases.join(" ").split(/\s+/)) if (w) words.push({w, final: true});
  if (finalText == null) for (const w of (session.view.interim || "").split(/\s+/)) if (w) words.push({w, final: false});
  const fixed = new Set((session.view.changes || []).map(c => c.to));
  if (!session.prefixNode) {
    session.prefixNode = make("span", session.prefix + (session.prefix && !/\s$/.test(session.prefix) ? " " : ""), "dictation-prefix");
    session.caret = make("span", null, "dictation-caret");
    layer.replaceChildren(session.prefixNode, session.caret);
  }
  let fresh = 0;
  words.forEach((item, i) => {
    const old = session.nodes[i];
    if (old && old.textContent === item.w) { old.classList.toggle("heard", !item.final); return; }
    const node = make("span", item.w, "dictation-word" + (item.final ? "" : " heard") + (item.final && fixed.has(item.w) ? " fixed" : ""));
    node.style.animationDelay = Math.min(fresh++ * 45, 360) + "ms";
    if (old) old.replaceWith(node); else layer.insertBefore(node, session.caret);
    session.nodes[i] = node;
  });
  for (const extra of session.nodes.splice(words.length)) extra.remove();
  const text = words.map(x => x.w).join(" ");
  draft.value = session.prefix + (session.prefix && text && !/\s$/.test(session.prefix) ? " " : "") + text;
  growComposer();
  layer.scrollTop = layer.scrollHeight;
}

async function finishLive(session) {
  if (session.ending) return;                     // already finishing; Esc meanwhile sets discard, checked below
  session.ending = true;
  clearInterval(session.timer);
  session.stream.getTracks().forEach(track => track.stop());
  session.audio.close();
  if (!session.discard) {
    transcribing = true;
    mic.classList.remove("recording"); mic.classList.add("transcribing");
    mic.disabled = true;
    notice("Writing the last words…");
    try {
      await session.sending?.catch(() => {});
      if (session.pendingSize && !session.discard) await sendAudio(session, true);
      if (!session.discard) {
        const view = await (await api("speech/" + session.id + "/finish", {keep: spellingOn() ? keptWords() : ["*"]})).json();
        session.view = view;
        renderDictation(session, view.text || "");
        notice((view.changes || []).length ? "Spelling corrected: " + view.changes.slice(-3).map(c => c.from + " → " + c.to).join(", ") : "");
      }
    } catch (error) {
      if (!session.discard) notice(error.message);
    } finally {
      transcribing = false;
    }
  }
  if (session.discard) {
    api("speech/" + session.id + "/cancel", {}).catch(() => {});
    draft.value = session.prefix;
    notice("");
  }
  listening = null;
  leaveDictation();
  micIdle();
  growComposer();
  if (!session.discard) {
    draft.focus();
    draft.setSelectionRange(draft.value.length, draft.value.length);
  }
}

function leaveDictation() {
  const composer = $("composer");
  if (!composer.classList.contains("dictating")) return;
  composer.classList.add("dictation-done");
  composer.classList.remove("dictating");
  setTimeout(() => { composer.classList.remove("dictation-done"); if (!listening) layer.replaceChildren(); }, 350);
}

// ---- a recorded clip ----
async function finishRecording(session) {
  if (listening !== session) return;
  listening = null;
  clearInterval(session.timer);
  session.stream.getTracks().forEach(track => track.stop());
  session.audio?.close();
  if (session.discard) { micIdle(); notice(""); return; }
  const blob = new Blob(session.chunks, {type: session.recorder.mimeType || "audio/webm"});
  if (performance.now() - session.start < 600 || blob.size < 2000) {
    micIdle(); notice("That was too short. Press the mic, speak, then press it again."); return;
  }
  transcribing = true;
  mic.classList.remove("recording"); mic.classList.add("transcribing");
  mic.disabled = true;
  notice("Turning your speech into text…");
  try {
    const form = new FormData();
    form.append("file", blob, "dictation." + (blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm"));
    const r = await fetch("/api/transcribe", {method: "POST", body: form});
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(typeof data.detail === "string" ? data.detail : "Dictation failed (" + r.status + ").");
    const text = (data.text || "").trim();
    if (!text) { notice("That clip was too short or silent. Press the mic, speak, then press it again."); return; }
    const prefix = session.prefix;
    draft.value = prefix + (prefix && !/\s$/.test(prefix) ? " " : "") + text;
    notice("");
    growComposer();
  } catch (error) {
    notice(error.message);
  } finally {
    transcribing = false;
    micIdle();
    draft.focus();
    draft.setSelectionRange(draft.value.length, draft.value.length);
  }
}

function startRecording(stream) {
  const type = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find(t => MediaRecorder.isTypeSupported(t));
  const recorder = new MediaRecorder(stream, type ? {mimeType: type} : undefined);
  const session = {kind: "clip", recorder, stream, chunks: [], start: performance.now(), prefix: draft.value, loudest: 0};
  try {
    const audio = new AudioContext();
    const analyser = audio.createAnalyser();
    audio.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    session.audio = audio;
    session.level = () => { analyser.getFloatTimeDomainData(samples); for (const v of samples) session.loudest = Math.max(session.loudest, Math.abs(v)); };
  } catch { session.level = () => { session.loudest = 1; }; }
  recorder.ondataavailable = event => { if (event.data.size) session.chunks.push(event.data); };
  recorder.onstop = () => finishRecording(session);
  recorder.start(250);
  listening = session;
  draft.readOnly = true;
  mic.classList.add("recording");
  icon(mic, "Finish dictation (Enter or Ctrl+M)", "stop");
  mic.setAttribute("aria-pressed", "true");
  const tick = () => {
    const seconds = Math.floor((performance.now() - session.start) / 1000);
    session.level();
    if (seconds >= 2 && session.loudest < 0.001)
      notice("No sound is reaching WESLA: this microphone is blocked or muted. The Claude app's browser pane blocks microphones, so open http://127.0.0.1:7860 in Chrome or Edge to dictate.");
    else
      notice("Listening… " + seconds + " s. Press the mic or Enter when you finish, Esc to cancel.");
    if (seconds >= MAX_RECORDING_S) endDictation(false);
  };
  tick();
  session.timer = setInterval(tick, 500);
}

function toggleDictation() {
  if (transcribing) return;
  if (listening) { endDictation(false); return; }
  if (busy) return;
  if (location.hash && location.hash !== "#chat") location.hash = "chat";
  startDictation();
}
mic.onclick = toggleDictation;
document.addEventListener("keydown", event => {
  if (!listening) return;
  if (event.key === "Enter") { event.preventDefault(); event.stopImmediatePropagation(); endDictation(false); }
  if (event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); endDictation(true); }
}, true);

// ---------- spelling while typing ----------
// When a word is finished (space or punctuation), WESLA checks it on this computer and fixes a clear typo.
// Backspace right after a fix, or Undo on the note, puts the word back, and WESLA leaves it alone from then on.
let lastFix = null, fixing = false;
const spellChip = $("spell-chip");
function showFix(from, to) {
  spellChip.replaceChildren(make("span", from, "spell-from"), make("span", " → "), make("strong", to),
    button("Undo", undoFix, "spell-undo"));
  spellChip.hidden = false;
  spellChip.classList.remove("show"); void spellChip.offsetWidth; spellChip.classList.add("show");
  clearTimeout(showFix.timer);
  showFix.timer = setTimeout(() => { spellChip.hidden = true; }, 4500);
}
function replaceRange(start, end, text) {
  const caret = draft.selectionStart;
  fixing = true;
  draft.focus();
  draft.setSelectionRange(start, end);
  if (!document.execCommand("insertText", false, text)) draft.setRangeText(text);   // execCommand keeps Ctrl+Z working
  fixing = false;
  const moved = caret >= end ? caret + text.length - (end - start) : caret;
  draft.setSelectionRange(moved, moved);
  growComposer();
}
function undoFix() {
  if (!lastFix) return;
  const {start, word, fix} = lastFix;
  if (draft.value.slice(start, start + fix.length) === fix) replaceRange(start, start + fix.length, word);
  keepWord(word);
  lastFix = null;
  spellChip.hidden = true;
  notice("Kept “" + word + "”. WESLA won't change it again.");
}
function looksLikeCode(text) {
  const line = text.slice(text.lastIndexOf("\n") + 1);
  return /```/.test(text) || /[{};=<>$#@]|\w\.\w|\w\(|https?:|\\|\/\w/.test(line);
}
async function checkWord(start, word, previous, sentenceStart) {
  try {
    const r = await (await api("spell", {word, previous, sentence_start: sentenceStart, keep: keptWords()})).json();
    const fix = r.suggestion;
    if (!fix || fix === word || listening || draft.value.slice(start, start + word.length) !== word) return;
    if (/[A-Za-z']/.test(draft.value[start + word.length] || "")) return;        // the word has changed since
    replaceRange(start, start + word.length, fix);
    lastFix = {start, word, fix, end: start + fix.length + 1};
    showFix(word, fix);
  } catch {}
}
draft.addEventListener("input", event => {
  if (fixing) return;
  // one key, or a few words at once from voice typing or a phone keyboard; not a paste
  if (event.inputType !== "insertText" || !/[\s.,!?;:)]$/.test(event.data || "") || (event.data || "").length > 40) { if (event.inputType !== "deleteContentBackward") lastFix = null; return; }
  lastFix = null;
  if (!spellingOn() || listening) return;
  const end = draft.selectionStart - 1;
  const before = draft.value.slice(0, end);
  const m = /(^|[^A-Za-z'’\-_/.@#\d])([A-Za-z][a-z']{2,})$/.exec(before);
  if (!m || looksLikeCode(before)) return;
  const word = m[2], start = end - word.length;
  const prev = /([A-Za-z']+)[^A-Za-z']*$/.exec(before.slice(0, start));
  checkWord(start, word, prev ? prev[1] : "", /(^|[.!?]\s+|\n\s*)$/.test(before.slice(0, start)));
});
draft.addEventListener("keydown", event => {
  // Backspace straight after a fix undoes it, like a phone keyboard
  if (event.key === "Backspace" && lastFix && draft.selectionStart === draft.selectionEnd && draft.selectionStart === lastFix.end) {
    event.preventDefault();
    undoFix();
  }
});

function stopVoice() { endDictation(); stopSpeaking(); }
window.addEventListener("pagehide", stopVoice);
function fresh() { return {id: crypto.randomUUID(), messages: [], model: ""}; }
function save() {
  chats = [current, ...chats.filter(c => c.id !== current.id)];
  try { localStorage.setItem("wesla.chats", JSON.stringify(chats)); }
  catch { notice("Browser storage is full. Download this chat to keep a copy."); }
}
async function api(path, body, method = body === undefined ? "GET" : "POST") {
  const r = await fetch("/api/" + path, body === undefined ? {method} : {method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  if (!r.ok) {
    const data = await r.json().catch(() => ({}));
    throw Error(typeof data.detail === "string" ? data.detail : "Request failed (" + r.status + ").");
  }
  return r;
}
function modal(title) {
  $("dialogTitle").textContent = title;
  $("dialogBody").replaceChildren();
  if (!$("dialog").open) $("dialog").showModal();
  return $("dialogBody");
}
$("close").onclick = () => $("dialog").close();
// Pop-up windows close when you tap or click anywhere outside them (and with Esc).
// The press must start outside too, so selecting text inside and releasing outside keeps it open.
let pressedOutside = false;
const outsideDialog = e => {
  const r = $("dialog").getBoundingClientRect();
  return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
};
$("dialog").addEventListener("pointerdown", e => { pressedOutside = e.target === $("dialog") && outsideDialog(e); });
$("dialog").addEventListener("click", e => {
  if (pressedOutside && e.target === $("dialog") && outsideDialog(e)) $("dialog").close();
  pressedOutside = false;
});
function downloadMenu(title, payload, name) {
  const box = modal(title);
  for (const [ext,label] of [["pdf","PDF document"],["docx","Word document (.docx)"],["xlsx","Excel workbook (.xlsx)"],["json","JSON data"]]) {
    box.append(button(label, async () => {
      const r = await api("export", {...payload, format:ext});
      const url = URL.createObjectURL(await r.blob());
      const a = make("a"); a.href = url; a.download = name + "." + ext; a.click();
      setTimeout(() => URL.revokeObjectURL(url),30000); $("dialog").close(); notice("Download started.");
    }));
  }
}
function textWithSources(m) { return [m.text,...(m.sources || [])].join("\n\n"); }
async function share(m) {
  const text = textWithSources(m);
  if (navigator.share) { try { await navigator.share({text}); } catch(e) { if(e.name !== "AbortError") throw e; } }
  else { await navigator.clipboard.writeText(text); notice("Answer and sources copied for sharing."); }
}
function sourceList(m) {
  const box = modal("Sources");
  if (!m.sources.length) box.append(make("p","This answer has no cited sources."));
  for (const url of m.sources) {
    if (/^https?:\/\//i.test(url)) {
      const a = make("a",url); a.href=url; a.target="_blank"; a.rel="noopener noreferrer"; box.append(a);
    } else box.append(make("p",url));
  }
}
async function feedback(m, rating, correction="") {
  await api("feedback",{id:m.id,rating,correction});
  m.vote = rating; save(); draw(); $("dialog").close(); notice("Feedback saved.");
}
function copyButton(label, text) {
  const control = button(label, async () => {
    await navigator.clipboard.writeText(text);
    icon(control, label, "check");
    notice(label.slice(5) + " copied.");
    setTimeout(() => icon(control, label, "copy"), 1400);
  }, "action");
  return icon(control, label, "copy");
}
function fileCard(file) {
  const name = file.name || file;
  const canPreview = file.id || file.chunks?.length;
  const card = canPreview ? button("", () => openPreview(file, card), "file-card") : make("div", null, "file-card");
  const extension = name.split(".").at(-1).toUpperCase();
  const type = name.includes(".") ? extension.slice(0, 8) : "FILE";
  const label = make("span", null, "file-card-label");
  label.append(make("strong", name), make("small", file.removed ? "Removed" : type));
  card.append(make("span",type,"file-card-icon"), label);
  if (canPreview) card.setAttribute("aria-label", "Preview " + name);
  card.title = name;
  return card;
}

let previewState;
function openPreview(file, trigger) {
  closeSideChat();
  closeRunner();
  previewState = {file, trigger, part:0, sheet:0, zoom:100};
  $("file-preview-title").textContent = file.name;
  $("file-preview-info").textContent = file.size ? Math.ceil(file.size / 1024) + " KB" : "";
  const download = $("file-preview-download");
  download.hidden = !file.id;
  if (file.id) download.href = "/api/artifacts/" + file.id + "/download";
  $("file-preview").hidden = false;
  document.body.classList.add("preview-open");
  $("file-preview-close").focus();
  loadPreview(previewState);
}

function closePreview() {
  if (!previewState) return;
  const {trigger} = previewState;
  previewState = null;
  $("file-preview").hidden = true;
  document.body.classList.remove("preview-open");
  $("file-preview-body").replaceChildren();
  $("file-preview-controls").replaceChildren();
  if (trigger.isConnected) trigger.focus();
}
$("file-preview-close").onclick = closePreview;
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !$("dialog").open) closePreview();
});

async function loadPreview(view) {
  const body = $("file-preview-body"), controls = $("file-preview-controls");
  controls.replaceChildren();
  body.textContent = "Loading preview…";
  let data;
  try {
    data = view.file.id
      ? await (await api("artifacts/" + view.file.id + "/preview?part=" + view.part + "&sheet=" + view.sheet)).json()
      : {kind:"document",blocks:view.file.chunks.map(chunk => ({label:chunk.source,text:chunk.text}))};
  } catch (error) {
    if (previewState === view) body.textContent = error.message;
    return;
  }
  if (previewState !== view) return;
  body.replaceChildren();
  body.scrollTop = body.scrollLeft = 0;
  const content = "/api/artifacts/" + view.file.id + "/preview/content?part=" + view.part;
  if (data.kind === "pdf" || data.kind === "image") {
    const img = make("img",null,data.kind === "pdf" ? "preview-pdf" : "preview-image");
    img.src = content;
    img.alt = data.kind === "pdf" ? "PDF page " + (view.part + 1) : data.name;
    img.onerror = () => img.replaceWith(make("p","This image could not be rendered. Download the original to open it."));
    body.append(img);
    if (data.kind === "pdf") {
      const scale = make("span");
      const zoom = amount => {
        view.zoom = Math.max(50, Math.min(200, view.zoom + amount));
        img.style.width = view.zoom + "%";
        scale.textContent = view.zoom + "%";
        smaller.disabled = view.zoom === 50;
        larger.disabled = view.zoom === 200;
      };
      const smaller = button("−",() => zoom(-25),"action");
      const larger = button("+",() => zoom(25),"action");
      smaller.setAttribute("aria-label","Zoom out");
      larger.setAttribute("aria-label","Zoom in");
      controls.append(smaller,scale,larger);
      zoom(0);
    }
  } else if (data.kind === "audio" || data.kind === "video") {
    const player = make(data.kind);
    player.controls = true;
    player.src = content;
    player.onerror = () => player.replaceWith(make("p","Your browser could not play this file. Download the original to open it."));
    body.append(player);
  } else if (data.kind === "table") {
    if (data.sheets?.length) {
      const sheet = make("select");
      sheet.setAttribute("aria-label","Worksheet");
      data.sheets.forEach((name,index)=>sheet.add(new Option(name,index)));
      sheet.value = view.sheet;
      sheet.onchange = () => { view.sheet = Number(sheet.value); view.part = 0; loadPreview(view); };
      controls.append(sheet);
    }
    const table = make("table",null,"preview-table");
    const rows = make("tbody");
    data.rows.forEach((cells,index)=>{
      const row = make("tr");
      const number = make("th",data.first_row+index);
      number.scope = "row";
      row.append(number,...cells.map(cell=>make("td",cell)));
      rows.append(row);
    });
    table.append(rows);
    body.append(table);
    if (!data.rows.length) body.append(make("p","This sheet has no rows to show."));
    if (data.clipped_columns) body.append(make("p","Preview shows the first 30 columns."));
  } else if (data.kind === "document") {
    const documentText = make("div",null,"preview-document");
    documentText.append(...data.blocks.map(block => {
      const section = make("section");
      section.append(make("small",block.label),make("p",block.text));
      return section;
    }));
    body.append(documentText);
    if (!data.blocks.length) documentText.append(make("p","No readable text in this file."));
  } else if (data.kind === "text") {
    body.append(make("pre",data.text));
  } else {
    body.append(make("p",data.reason));
  }
  if (data.truncated) body.append(make("p","Preview is truncated. Download the original to see the rest."));
  if (data.kind === "pdf" || data.kind === "table") {
    const move = amount => { view.part += amount; loadPreview(view); };
    const previous = button("Previous",() => move(-1),"action");
    const next = button("Next",() => move(1),"action");
    previous.disabled = view.part === 0;
    next.disabled = data.kind === "pdf" ? view.part + 1 >= data.pages : !data.more;
    const position = data.kind === "pdf"
      ? "Page " + (view.part + 1) + " of " + data.pages
      : data.rows.length ? "Rows " + data.first_row + "–" + (data.first_row + data.rows.length - 1) : "No rows";
    controls.prepend(previous,make("span",position),next);
  }
}

function question(m) {
  const group = make("div",null,"query");
  const bubble = make("div",m.text,"user");
  if (m.attachments?.length) {
    const attachments = make("div", null, "query-files");
    attachments.append(...m.attachments.map(fileCard));
    if (m.carried) attachments.append(make("small", "Using the file from your earlier message", "carried-note"));
    group.append(attachments);
  }
  const actions = make("div",null,"actions");
  actions.append(copyButton("Copy question",m.text));
  const reusable = (m.attachments || []).filter(file => file.id || file.chunks);
  if (reusable.length) {
    const reuse = button("Reuse files", () => attachFiles(reusable));
    reuse.disabled = busy || uploading;
    actions.append(reuse);
  }
  if (m.quote) group.append(make("blockquote",m.quote,"sent-quote"));
  group.append(bubble);
  if (m.failed) group.append(make("small", "Reply failed. You can send this question again."));
  group.append(actions);
  return group;
}
// Where an answer came from, in the colours of the logo: teal = checked sources, amber = remembered.
function routeBadge(m) {
  const d = m.details || {};
  const web = (m.sources || []).filter(url => /^https?:\/\//i.test(url)).length;
  let label, kind;
  if (d.safety) { label = "Safety rule"; kind = "safety"; }
  else if (d.generator === "Answer memory") { label = "Remembered answer"; kind = "memory"; }
  else if (d.generator === "Permanent memory") { label = "Saved to memory"; kind = "memory"; }
  else if (m.route === "memory") { label = "From memory"; kind = "memory"; }
  else if (m.route === "code") { label = d.skills?.length ? "Coding model + " + d.skills.length + (d.skills.length === 1 ? " skill" : " skills") : "Coding model"; kind = "files"; }
  else if (m.route === "create") { label = m.creations?.length ? (m.creations[0].kind === "image" ? "Made a picture" : "Made a file") : "Not made"; kind = m.creations?.length ? "files" : "safety"; }
  else if (m.route === "link") { label = m.sources?.length ? "Read the link" : "Link not opened"; kind = m.sources?.length ? "web" : "model"; }
  else if (m.route === "files" || m.route === "quote") { label = d.medicine ? "Read from your photo" : "From your file"; kind = "files"; }
  else if (m.route === "web" && web) { label = "Checked " + web + (web === 1 ? " source" : " sources"); kind = "web"; }
  else if (d.generator === "built-in") return null;
  else { label = "Model knowledge"; kind = "model"; }
  const badge = make("span", label, "route-badge " + kind);
  badge.title = d.skills?.length ? "Skills used: " + d.skills.join(", ") : (d.route_reason || label);
  return badge;
}

function answer(m, index) {
  const article = make("article",null,"answer"), by = make("div",null,"by");
  article.dataset.index = index;
  const logo = make("img"); logo.src="/assets/wesla.svg"; logo.alt="";
  by.append(logo,document.createTextNode("Wesla"));
  const badge = routeBadge(m);
  if (badge) by.append(badge);
  if(m.recalled) by.append(make("span","from this chat","elapsed"));
  else if(Number.isFinite(m.seconds)) by.append(make("span",m.seconds.toFixed(1)+" s","elapsed"));
  const content = make("div",null,"content");
  // Markdown is rendered by the server with raw HTML disabled.
  content.innerHTML = m.html;
  for (const pre of content.querySelectorAll("pre")) {
    const code = pre.querySelector("code") || pre;
    const lang = [...code.classList].find(name => name.startsWith("language-"));
    const block = make("div", null, "code-block");
    const toolbar = make("div", null, "code-toolbar");
    toolbar.append(make("span", lang?.slice(9) || "Code"), copyButton("Copy code", code.textContent));
    pre.replaceWith(block);
    block.append(toolbar, pre);
  }
  for (const table of [...content.querySelectorAll("table")]) {
    const wrap = make("div",null,"tablewrap");
    table.replaceWith(wrap); wrap.append(table);
    const rows = Array.from(table.rows, row => Array.from(row.cells,c => c.innerText || c.textContent));
    const toolbar = make("div", null, "table-toolbar");
    const tsvCell = value => /["\t\r\n]/.test(value) ? '"' + value.replaceAll('"','""') + '"' : value;
    toolbar.append(icon(button("Download table",() => downloadMenu("Download table",{rows},"wesla-table"),"action tablebtn"),"Download table","download"),
      copyButton("Copy table", rows.map(row => row.map(tsvCell).join("\t")).join("\n")));
    wrap.after(toolbar);
  }
  const codeBar = decorateCode(content, m, index);
  const actions = make("div",null,"actions");
  if (canSpeak) {
    const control = button("Read aloud", () => readReply(m, control));
    const playing = speaking?.message === m;
    if (playing) playbackControl = control;
    actions.append(icon(control, playing ? "Stop reading" : "Read aloud", playing ? "stop" : "speaker"));
  }
  const up = button("Like",()=>feedback(m,1)), down = button("Dislike",()=>{
    const box = modal("Give feedback"), input = make("textarea");
    input.placeholder="Optional correction"; input.setAttribute("aria-label","Optional correction");
    box.append(input,button("Submit dislike",()=>feedback(m,-1,input.value)));
  });
  if(m.vote) { up.disabled=down.disabled=true; (m.vote===1?up:down).className="selected"; }
  actions.append(icon(up,"Like","like"),icon(down,"Dislike","dislike"),icon(button("Share",()=>share(m)),"Share","share"),
    icon(button("Sources",()=>sourceList(m)),m.sources.length+" sources","sources"),
    button("•••",()=>{
      const box=modal("Answer options");
      box.append(button("Copy answer",async()=>{await navigator.clipboard.writeText(textWithSources(m)); $("dialog").close();notice("Copied.");}),
        button("Download answer",()=>downloadMenu("Download answer",{messages:[m]},"wesla-answer")),
        button("Rewrite in a new chat",()=>{
          if(busy) return;
          const previous=current.messages.slice(0,index), q=previous.pop();
          if(!q || q.role!=="user") return;
          stopVoice();
          current={...fresh(),model:current.model,messages:previous,
            files:(q.attachments || []).filter(file => file.id || file.chunks)}; $("dialog").close(); draw(); send(q.text);
        }),button("Routing, verification & learning",()=>{
          modal("Answer details").append(make("pre",JSON.stringify({route:m.route,...m.details,decisions:m.decisions},null,2)));
        }));
    },"more"));
  actions.lastChild.setAttribute("aria-label","More answer options");
  const made = decorateCreations(m);
  article.append(by,content,...(made ? [made] : []),...(codeBar ? [codeBar] : []),actions); return article;
}
function chatName(chat) {
  return chat.title || chat.messages[0]?.text || "New chat";
}

function renameChat(chat) {
  const box = modal("Rename chat");
  const input = make("input");
  input.value = chatName(chat);
  input.setAttribute("aria-label", "Chat name");
  const apply = button("Save name", () => {
    const title = input.value.trim();
    if (!title) return;
    const updated = chats.map(c => c.id === chat.id ? {...c, title} : c);
    localStorage.setItem("wesla.chats", JSON.stringify(updated));
    chats = updated;
    if (current.id === chat.id) current = chats.find(c => c.id === chat.id);
    $("dialog").close();
    draw();
  });
  input.oninput = () => { apply.disabled = !input.value.trim(); };
  input.onkeydown = e => { if (e.key === "Enter" && !e.isComposing) apply.click(); };
  box.append(input, apply);
  input.focus(); input.select();
}

function confirmDeleteChat(chat) {
  const box = modal("Delete chat?");
  box.append(make("p", "Remove “" + chatName(chat) + "” from this browser’s chat history?"),
    button("Cancel", () => $("dialog").close()),
    button("Delete chat", () => {
      const remaining = chats.filter(c => c.id !== chat.id);
      localStorage.setItem("wesla.chats", JSON.stringify(remaining));
      chats = remaining;
      if (current.id === chat.id) {
        stopVoice();
        current = chats[0] || fresh();
        $("question").value = "";
      }
      $("dialog").close();
      draw();
    }));
}

function historyRow(chat) {
  const row = make("div", null, "history-row");
  const name = chatName(chat);
  const open = button(name, () => {
    if (busy || uploading) return;
    if (location.hash !== "#chat") location.hash = "chat";
    closeSideChat();
    stopVoice();
    current = chat;
    $("question").value = "";
    notice(""); draw();
    if (innerWidth <= 750) document.body.classList.add("closed");
  });
  open.title = name;
  if (chat.id === current.id) row.classList.add("active");
  const more = button("•••", () => {
    if (chat.id === current.id && (busy || uploading)) return;
    const box = modal("Chat options");
    box.append(button("Rename", () => renameChat(chat)), button("Delete", () => confirmDeleteChat(chat)));
  }, "history-more");
  more.title = "Options for " + name;
  more.setAttribute("aria-label", more.title);
  more.disabled = chat.id === current.id && (busy || uploading);
  row.append(open, more);
  return row;
}

let selectedExcerpt, selectionFrame, sideChat;

function updateSelectionActions() {
  selectionFrame = 0;
  const toolbar = $("selection-actions");
  const selection = window.getSelection();
  const node = selection?.anchorNode;
  const anchor = (node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement);
  const content = anchor?.closest("#messages .answer .content");
  const text = selection?.toString().trim();
  if (!text || !selection.rangeCount || busy || uploading || !content ||
      !content.contains(selection.focusNode) || $("scroll").getBoundingClientRect().height === 0 ||
      $("dialog").open) {
    toolbar.hidden = true;
    selectedExcerpt = null;
    return;
  }
  const bounds = selection.getRangeAt(0).getBoundingClientRect();
  const visible = $("scroll").getBoundingClientRect();
  if (bounds.bottom < visible.top || bounds.top > visible.bottom) {
    toolbar.hidden = true;
    selectedExcerpt = null;
    return;
  }
  const index = Number(content.closest("article").dataset.index);
  const prior = current.messages[index - 1];
  const files = prior?.forgotten || current.messages[index]?.forgotten ? [] :
    (prior?.attachments || []).filter(file => file.id || file.chunks);
  selectedExcerpt = {text, files, trigger:content};
  toolbar.hidden = false;
  toolbar.style.left = Math.max(8,Math.min(innerWidth-toolbar.offsetWidth-8,
    bounds.left+bounds.width/2-toolbar.offsetWidth/2))+"px";
  toolbar.style.top = Math.max(8,bounds.top-toolbar.offsetHeight-8)+"px";
}

function scheduleSelectionActions() {
  if (!selectionFrame) selectionFrame = requestAnimationFrame(updateSelectionActions);
}
document.addEventListener("selectionchange",scheduleSelectionActions);
document.addEventListener("scroll",scheduleSelectionActions,true);
window.addEventListener("resize",scheduleSelectionActions);
$("selection-actions").onpointerdown = event => event.preventDefault();

function takeSelection() {
  const excerpt = selectedExcerpt;
  if (!excerpt || busy || uploading) return null;
  if (excerpt.text.length > 6000) {
    notice("Select up to 6,000 characters to ask about an excerpt.");
    return null;
  }
  selectedExcerpt = null;
  $("selection-actions").hidden = true;
  window.getSelection().removeAllRanges();
  return excerpt;
}

function renderDraftQuote() {
  $("quote-draft").replaceChildren();
  if (!current.quote) return;
  const remove = button("×",() => {
    delete current.quote;
    save();
    renderDraftQuote();
    $("question").focus();
  });
  remove.setAttribute("aria-label","Remove quoted text");
  remove.title = "Remove quoted text";
  $("quote-draft").append(make("blockquote",current.quote.text),remove);
}

$("selection-add").onclick = () => {
  const excerpt = takeSelection();
  if (!excerpt) return;
  current.quote = {text:excerpt.text,files:excerpt.files};
  save();
  renderDraftQuote();
  $("question").focus();
};

function closeSideChat() {
  const side = sideChat;
  if (!side) return;
  sideChat = null;
  if (side.run) {
    api("stop/"+side.run.id,{}).catch(()=>{});
    side.run.controller.abort();
  }
  $("side-chat").hidden = true;
  document.body.classList.remove("side-chat-open");
  if (side.trigger.isConnected) $("question").focus();
}
$("side-chat-close").onclick = closeSideChat;
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !$("dialog").open) {
    closeSideChat();
    window.getSelection()?.removeAllRanges();
  }
});

$("selection-side").onclick = () => {
  const excerpt = takeSelection();
  if (!excerpt) return;
  closePreview();
  closeSideChat();
  closeRunner();
  sideChat = {...excerpt,model:current.model,history:[]};
  $("side-quote").textContent = excerpt.text;
  $("side-question").value = "";
  $("side-status").textContent = "";
  $("side-send").textContent = "Send";
  $("side-messages").replaceChildren();
  $("side-chat").hidden = false;
  document.body.classList.add("side-chat-open");
  $("side-question").focus();
};

$("side-composer").onsubmit = async event => {
  event.preventDefault();
  const side = sideChat;
  if (!side) return;
  if (side.run) {
    const run = side.run;
    try {
      const stopped = await (await api("stop/"+run.id,{})).json();
      if (stopped.stopped) run.controller.abort();
    } catch (error) {
      if (sideChat === side && side.run === run) $("side-status").textContent = error.message;
    }
    return;
  }
  const text = $("side-question").value.trim();
  if (!text) return;
  const run = {id:crypto.randomUUID(),controller:new AbortController()};
  side.run = run;
  $("side-status").textContent = "Working…";
  $("side-send").textContent = "Stop";
  $("side-question").value = "";
  const messages = $("side-messages");
  const question = make("p",text,"user");
  messages.append(question);
  messages.scrollTop = messages.scrollHeight;
  try {
    const body = {request_id:run.id,text,selected_text:side.text,model:side.model,files:side.files,history:side.history};
    const answer = await streamAnswer(body, run, messages, messages);
    if (sideChat !== side) return;
    side.history.push({role:"user",text},{role:"assistant",text:answer.text});
    const reply = make("div",null,"content");
    reply.innerHTML = answer.html;
    if (answer.sources?.length) reply.append(button("Sources",()=>sourceList(answer)));
    messages.append(reply);
    $("side-status").textContent = "";
  } catch (error) {
    if (sideChat !== side) return;
    question.remove();
    $("side-question").value = text;
    $("side-status").textContent = error.name === "AbortError" ? "Response stopped." : error.message;
  } finally {
    if (sideChat === side) {
      side.run = null;
      $("side-send").textContent = "Send";
      messages.scrollTop = messages.scrollHeight;
    }
  }
};
$("side-question").onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && !sideChat?.run) {
    event.preventDefault();
    $("side-composer").requestSubmit();
  }
};

function draw() {
  mic.disabled = busy || transcribing;
  renderDraftQuote();
  $("files").replaceChildren(...(current.files||[]).map((f,i)=>{
    const b=button(f.name+" ×",()=>{if(busy)return;current.files.splice(i,1);save();draw();});
    b.disabled=busy; b.title="Remove "+f.name;return b;
  }));
  $("messages").replaceChildren(...current.messages.map((m,i)=>m.role==="assistant"?answer(m,i):question(m)));
  $("welcome").hidden=!!current.messages.length;
  $("title").textContent=chatName(current);
  $("download").disabled=!current.messages.length;
  renderPicker();
  renderRecent();
  growComposer();
}
function renderRecent() {
  const term = $("chat-search").value.trim().toLowerCase();
  const matches = term ? chats.filter(chat => chatName(chat).toLowerCase().includes(term) ||
    chat.messages.some(m => m.text?.toLowerCase().includes(term))) : chats;
  $("recent").replaceChildren(...matches.map(historyRow));
  if (term && !matches.length) $("recent").append(make("p", "No chats match “" + term + "”.", "history-empty"));
  else if (!chats.length) $("recent").append(make("p", "Your chats will appear here.", "history-empty"));
}
$("chat-search").oninput = renderRecent;
$("chat-search").onkeydown = e => {
  if (e.key === "Escape") { e.target.value = ""; renderRecent(); $("question").focus(); }
  if (e.key === "Enter") $("recent").querySelector(".history-row button")?.click();
};
let active, uploading=false;
function theme(mode) {
  document.documentElement.dataset.theme=mode;
  $("appearance").value=mode;
  localStorage.setItem("wesla.theme",mode);
}
theme(localStorage.getItem("wesla.theme")==="light"?"light":"dark");
$("appearance").onchange = e => theme(e.target.value);
function attachFiles(attachments) {
  if (busy || uploading) return;
  const draft = [...(current.files || [])];
  for (const entry of attachments) {
    if (!draft.some(file => entry.id ? file.id === entry.id : file === entry)) draft.push(entry);
  }
  if (draft.length > 4) throw Error("A chat message can include up to four files.");
  current.files = draft;
  save(); draw();
  notice("Files ready to send.");
  if (location.hash !== "#chat") location.hash = "chat";
  $("question").focus();
}

function confirmRemoveArtifact(entry) {
  const box = modal("Remove file?");
  const remove = button("Remove file", async () => {
    remove.disabled = true;
    try {
      await api("artifacts/" + entry.id, undefined, "DELETE");
      for (const chat of new Set([...chats, current])) {
        chat.files = chat.files?.filter(file => file.id !== entry.id);
        if (chat.quote) chat.quote.files = chat.quote.files?.filter(file => file.id !== entry.id);
        for (const message of chat.messages) {
          if (message.attachments) message.attachments = message.attachments.map(file =>
            file.id === entry.id ? {name:file.name, removed:true} : file);
        }
      }
      try { localStorage.setItem("wesla.chats", JSON.stringify(chats)); }
      catch { notice("File removed. Browser storage could not be updated."); }
      $("dialog").close();
      draw();
      await loadArtifacts("Removed " + entry.name + ".");
    } catch (error) {
      box.querySelector("[role=status]").textContent = error.message;
      remove.disabled = false;
    }
  });
  const feedback = make("p");
  feedback.setAttribute("role","status");
  box.append(make("p","Remove “" + entry.name + "” and its extracted text from Artifacts? It will no longer be available for download or follow-up questions."),
    button("Cancel", () => $("dialog").close()), remove, feedback);
}

async function loadArtifacts(message) {
  const list = $("artifact-list");
  list.textContent = "Loading files…";
  try {
    const entries = await (await api("artifacts")).json();
    list.replaceChildren(...entries.map(entry => {
      const row = make("div", null, "artifact-row");
      const description = make("div");
      description.append(fileCard(entry),
        make("div", Math.ceil(entry.size / 1024) + " KB · " + (entry.issue ? "Stored file" : "Ready to analyze"), "elapsed"));
      if (entry.issue) description.append(make("small", entry.issue));
      const menu = make("details", null, "artifact-menu");
      menu.name = "artifact-menu";
      const trigger = make("summary","•••");
      trigger.title = "Options for " + entry.name;
      trigger.setAttribute("aria-label",trigger.title);
      const actions = make("div", null, "artifact-options");
      const link = make("a", "Download");
      link.href = "/api/artifacts/" + entry.id + "/download";
      link.onclick = () => { menu.open = false; };
      const attach = button("Attach to chat", () => attachFiles([entry]));
      attach.disabled = Boolean(entry.issue) || busy || uploading;
      const remove = button("Remove", () => { menu.open = false; confirmRemoveArtifact(entry); });
      remove.disabled = busy || uploading;
      actions.append(link, attach, remove);
      menu.append(trigger, actions);
      row.append(description, menu);
      return row;
    }));
    if (message) {
      const feedback = make("p",message);
      feedback.setAttribute("role","status");
      list.prepend(feedback);
    }
    const legacy = chats.some(chat => chat.files?.some(file => !file.id));
    if (!entries.length) list.append(make("p", "Uploaded files will appear here."));
    if (legacy) list.append(make("p", "Some earlier attachments have extracted text only. Upload the originals using the chat composer to make them downloadable."));
  } catch (error) { list.textContent = error.message; }
}

function forgetTurns(indices) {
  if (busy || uploading) return;
  for (const index of indices) current.messages[index].forgotten = true;
  save();
  $("dialog").close();
  loadMemory();
}

$("clear-context").onclick = () => {
  const box = modal("Clear short-term memory?");
  box.append(make("p","Forget all current turns for future answers while keeping the visible transcript."),
    button("Cancel", () => $("dialog").close()),
    button("Clear context", () => forgetTurns(retainedHistory().map(turn => turn.index))));
};

function confirmMemoryRemoval(entry) {
  const box = modal("Remove memory record?");
  const status = make("p");
  status.setAttribute("role","status");
  const remove = button("Remove record", async () => {
    remove.disabled = true;
    try {
      await api("memory/" + entry.id, undefined, "DELETE");
      $("dialog").close();
      await loadMemory();
    } catch (error) {
      status.textContent = error.message;
      remove.disabled = false;
    }
  });
  box.append(make("p","Delete this passage from long-term memory and its local training queue entry?"),
    button("Cancel", () => $("dialog").close()), remove, status);
}

$("export-training").onclick = () => {
  const turns = retainedHistory();
  const examples = [];
  for (let i = 1; i < turns.length; i++) {
    const previous = turns[i-1], answer = turns[i];
    if (previous.role === "user" && answer.role === "assistant" && answer.index === previous.index + 1) {
      examples.push({kind:"learn",memory_id:-i,text:"Question: "+previous.text+"\nAnswer: "+answer.text});
    }
  }
  if (!examples.length) {
    $("training-export-status").textContent = "No complete retained exchanges in this chat.";
    return;
  }
  const file = new Blob([examples.map(example => JSON.stringify(example)).join("\n")+"\n"],
    {type:"application/x-ndjson"});
  const url = URL.createObjectURL(file);
  const link = make("a");
  link.href = url;
  link.download = "wesla-chat-training.jsonl";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url),30000);
  $("training-export-status").textContent = "Exported " + examples.length + " examples for review.";
};

let memoryOffset = 0;
async function loadMemory() {
  $("memory-counts").textContent = "Loading memory…";
  try {
    const history = retainedHistory().map(({role,text,index})=>({role,text,index}));
    const data = await (await api("memory", {history, offset:memoryOffset})).json();
    $("short-memory").replaceChildren(...data.short_term.map(turn => {
      const entry = make("div",null,"memory-entry");
      const remove = button("Forget turn", () => forgetTurns([turn.index]), "action");
      remove.disabled = busy || uploading;
      entry.append(make("p", (turn.role === "user" ? "You" : "WESLA") + " · " + turn.text), remove);
      return entry;
    }));
    $("clear-context").disabled = !history.length || busy || uploading;
    $("export-training").disabled = !history.length || busy;
    if (!data.short_term.length) $("short-memory").textContent = "No retained context in this chat.";
    $("memory-counts").textContent = data.counts.total + " records · " + (data.counts.queued || 0) +
      " queued · " + (data.counts.learned || 0) + " marked learned";
    const a = data.answers || {total:0, permanent:0, temporary:0};
    const plural = (n, one, many) => n + " " + (n === 1 ? one : many);
    $("answer-memory").replaceChildren(make("p", a.total
      ? plural(a.total, "answer", "answers") + " remembered: " + a.permanent + " kept permanently, " +
        a.temporary + " temporary until their time limit."
      : "No answers remembered yet.", "answer-memory-line"));
    $("training-counts").textContent = data.pending + " queue entries · " + data.columns + " registered adapters";
    $("long-memory").replaceChildren(...data.entries.map(entry => {
      const detail = make("details");
      const remove = button("Remove record", () => confirmMemoryRemoval(entry), "action");
      detail.append(make("summary", "#" + entry.id + " · " + entry.status + " · " + entry.knowledge.slice(0,100)),
        make("p",entry.knowledge), make("small", JSON.parse(entry.sources).join(" · ")), remove);
      return detail;
    }));
    $("memory-prev").disabled = memoryOffset === 0;
    $("memory-next").disabled = memoryOffset + 20 >= data.counts.total;
  } catch (error) { $("memory-counts").textContent = error.message; }
}
$("memory-prev").onclick = () => { memoryOffset = Math.max(0, memoryOffset - 20); loadMemory(); };
$("memory-next").onclick = () => { memoryOffset += 20; loadMemory(); };

function showPage() {
  const page = location.hash.slice(1);
  const pages = ["settings", "artifacts", "memory", "setup", "news"];
  document.body.classList.toggle("settings-open", pages.includes(page));
  for (const name of pages) $(name).hidden = name !== page;
  document.title = pages.includes(page) ? $(page+"-heading").textContent + " · Wesla" : "Wesla";
  if (innerWidth <= 750) document.body.classList.add("closed");
  if (pages.includes(page)) { stopVoice(); closeSideChat(); $(page+"-heading").focus(); }
  if (page === "artifacts") loadArtifacts();
  if (page === "memory") { memoryOffset = 0; loadMemory(); }
  if (page === "settings" || page === "setup") window.weslaSetup?.show(page);
}
addEventListener("hashchange", showPage);
showPage();
$("attach").onclick=()=>{if(!busy&&!uploading)$("fileInput").click();};
$("fileInput").onchange=e=>{const files=[...e.target.files];e.target.value="";uploadFiles(files);};
async function uploadFiles(files){
  if(busy||uploading||!files.length)return;
  if(location.hash!=="#chat"&&location.hash)location.hash="chat";
  const chat=current;
  const issues=[];
  uploading=true;$("attach").disabled=$("new").disabled=$("send").disabled=true;
  try {
    for(const file of files){
      if(file.size>15000000){issues.push(file.name + " exceeds 15 MB.");continue;}
      notice("Saving "+file.name+"…");
      const form=new FormData();form.append("file",file);
      const r=await fetch("/api/upload",{method:"POST",body:form});
      const data=await r.json();
      if(!r.ok){issues.push(data.detail);continue;}
      if(data.issue)issues.push(data.name + " saved to Artifacts for download only. " + data.issue);
      else if((chat.files||[]).length<4)(chat.files??=[]).push(data);
      else issues.push(data.name + " saved to Artifacts. This chat already has four files.");
    }
    notice(issues.join(" ") || "Files attached and saved to Artifacts.");
  }catch(e){notice(e.message);}
  finally{uploading=false;$("attach").disabled=$("new").disabled=$("send").disabled=false;if(chat.files?.length&&chat===current)save();draw();$("question").focus();}
}
let dragDepth=0;
const carriesFiles=e=>[...(e.dataTransfer?.types||[])].includes("Files");
addEventListener("dragenter",e=>{if(!carriesFiles(e))return;e.preventDefault();dragDepth++;$("drop-overlay").hidden=false;});
addEventListener("dragover",e=>{if(carriesFiles(e))e.preventDefault();});
addEventListener("dragleave",e=>{if(!carriesFiles(e))return;dragDepth=Math.max(0,dragDepth-1);if(!dragDepth)$("drop-overlay").hidden=true;});
addEventListener("drop",e=>{if(!carriesFiles(e))return;e.preventDefault();dragDepth=0;$("drop-overlay").hidden=true;uploadFiles([...e.dataTransfer.files]);});
$("question").addEventListener("paste",e=>{
  const files=[...(e.clipboardData?.files||[])];
  if(files.length){e.preventDefault();uploadFiles(files.map((f,i)=>f.name&&f.name!=="image.png"?f:new File([f],"pasted-image-"+Date.now()+(i?"-"+i:"")+"."+(f.type.split("/")[1]||"png"),{type:f.type})));}
});
function showActivity(run) {
  const stage = run.stopping ? "Stopping…" : run.stage;
  if ($("activity-stage").textContent !== stage) $("activity-stage").textContent = stage;
  const elapsed = Math.floor((performance.now() - run.start) / 1000);
  $("activity-time").textContent = "· " + elapsed + " s";
}

async function stop(){
  const run=active;if(!run||run.stopping)return;
  run.stopping=true;showActivity(run);
  try{
    const r=await api("stop/"+run.id,{});const result=await r.json();
    if(result.stopped)run.controller.abort();
    else run.stopping=false;
  }catch(e){run.stopping=false;notice(e.message);}
}
function retainedHistory() {
  return current.messages.flatMap((message,index) => message.forgotten || message.failed ? [] : [{...message,index}]);
}

function referencedFiles(text, history) {
  const question = text.toLowerCase();
  const turns = history.slice().reverse().filter(turn => turn.role === "user" && turn.attachments?.length);
  for (const turn of turns) {
    const named = turn.attachments.filter(file => (file.id || file.chunks) && question.includes(file.name.toLowerCase()));
    if (named.length) return named;
  }
  // A file from an earlier message is only reused when the new question is clearly about it:
  // it names the file, says "this image / the medicine / the attached pdf", or is a short follow-up
  // ("what are its side effects?"). A new topic ("I feel hot and tired, is it serious?") starts clean.
  const fileNoun = "(?:file|table|spreadsheet|sheet|workbook|document|doc|pdf|attachment|report|dataset|image|photo|picture|pic|screenshot|scan|medicine|tablet|capsule|strip|label|prescription|chart|graph|slide|page)s?";
  const refersToFile = new RegExp("\\b(?:this|that|the|these|those|attached|uploaded|previous|same|above|earlier)\\s+" + fileNoun + "\\b").test(question)
    || new RegExp("\\b(?:in|from|on)\\s+(?:the\\s+|this\\s+|my\\s+)?" + fileNoun + "\\b").test(question);
  const last = history.at(-1);
  const lastQuestion = history.findLast(turn => turn.role === "user");
  const words = question.split(/\s+/).filter(Boolean).length;
  const newTopic = /^(?:(?:hey|hi|hello|ok(?:ay)?|wesla)[, ]+)*(?:i am|i'm|im|i feel|i have|i've|my|we|tell me about|what is the|who is|who was|how to|how do|why do|when is|when did)\b/.test(question);
  const followUp = /^(?:(?:ok(?:ay)?|and|so)[, ]+)?(?:what about|how many|what else|what (?:are|were) the names?|(?:list|show|give me) (?:the )?(?:student )?names|can you elaborate|explain more|summari[sz]e|compare them)\b/.test(question)
    || (words <= 9 && /\b(?:that|those|these|them|their|it|its|above|same)\b/.test(question));
  const continuesFileAnswer = (last?.route === "files" || lastQuestion?.attachments?.length) && followUp
    && (!newTopic || /\b(?:take|use|apply|give|eat|swallow|drink|mix)\s+(?:it|this|them|these|that)\b/.test(question));
  if (!refersToFile && !continuesFileAnswer) return [];
  const recent = turns[0]?.attachments.filter(file => file.id || file.chunks) || [];
  const spreadsheets = recent.filter(file => /\.(?:xlsx|csv|tsv)$/i.test(file.name));
  return /\b(?:table|spreadsheet|sheet|workbook)s?\b/.test(question) && spreadsheets.length
    ? spreadsheets : recent;
}

async function streamAnswer(body, run, parent, scroll) {
  const response = await fetch("/api/ask/stream", {method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify(body), signal:run.controller.signal});
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw Error(typeof error.detail === "string" ? error.detail : "Request failed.");
  }
  const preview = make("div", null, "content stream-reply");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) throw Error("Connection lost before the reply finished.");
      buffer += value;
      let newline;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        const event = JSON.parse(buffer.slice(0, newline));
        buffer = buffer.slice(newline + 1);
        if (event.error) throw Error(event.error);
        if (event.answer) return event.answer;
        if (event.reset) preview.replaceChildren();
        if (event.delta) {
          const follow = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 80;
          if (!preview.isConnected) parent.append(preview);
          preview.append(event.delta);
          if (follow) scroll.scrollTop = scroll.scrollHeight;
        }
      }
    }
  } finally {
    run.scrollPosition = scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight < 80 ? null : scroll.scrollTop;
    preview.remove();
    reader.releaseLock();
  }
}

function recallKey(text) {
  return text.toLowerCase().trim()
    .replace(/^(?:hey|hello|hi)\b[,! ]*/,"")
    .replace(/^(?:(?:can|could) you )?(?:(?:please|plese) )?(?:tell me )?/,"")
    .replace(/\bprimeminister\b/g,"prime minister")
    .replace(/\binida\b/g,"india")
    .replace(/\bcurrent prime minister\b/g,"prime minister")
    .replace(/[?!.]+$/,"").replace(/\s+/g," ").trim();
}

function recalledAnswer(text, history, earlierSourced = false) {
  const key = recallKey(text);
  if (!/^(who is|what is|define|explain) /.test(key) ||
      /\b(it|its|this|that|those|these|he|she|they|his|her|their|again|refresh|verify|search|latest|now|today)\b/.test(key)) return;
  for (let i = history.length - 1; i > 0; i--) {
    const reply = history[i], prompt = history[i-1];
    if (reply.role !== "assistant" || prompt.role !== "user" || reply.index !== prompt.index + 1) continue;
    if (reply.details?.generator === "built-in" && /^(hello|hi|hey|thanks|thank you)[!. ]*$/i.test(prompt.text)) continue;
    const clarified = reply.details?.rewritten_query === "Who is the current prime minister of " + prompt.text.trim() + "?";
    const priorKey = recallKey(clarified ? reply.details.rewritten_query : prompt.text);
    if (priorKey === key && !prompt.attachments?.length && !prompt.quote &&
        (reply.modelChoice ?? "") === current.model &&
        (earlierSourced ? reply.sources?.some(url=>/^https?:\/\//i.test(url)) : Date.now()-reply.answeredAt < 300000) &&
        !reply.details?.no_sources && reply.vote !== -1 && (!/\b(prime minister|president)\b/.test(key) || reply.sources?.some(url=>/^https?:\/\//i.test(url)))) return reply;
  }
}

async function send(text) {
  if(busy||uploading)return;
  text=text.trim() || (current.quote ? "Explain this excerpt." : current.files?.length ? "Summarize each attached file." : "");
  if(!text)return;
  stopVoice();
  const history = retainedHistory();
  const draftFiles = current.files || [];
  const quote = current.quote;
  const carried = !draftFiles.length && !quote?.files?.length ? referencedFiles(text, history) : [];
  const attachments = draftFiles.length ? draftFiles : quote?.files?.length ? quote.files : carried;
  const cached = !attachments.length && !quote && recalledAnswer(text, history);
  if (cached && !current.messages.at(-1)?.failed) {
    const prompt = {role:"user",text,attachments:[]};
    const reply = {...cached,seconds:0,recalled:true};
    delete reply.index;
    current.messages.push(prompt, reply);
    $("question").value = "";
    notice("");
    $("messages").append(question(prompt), answer(reply, current.messages.length - 1));
    $("scroll").scrollTop = $("scroll").scrollHeight;
    save();
    renderRecent();
    if (spokenReplies.checked) readReply(reply, null);
    return;
  }
  busy=true; $("new").disabled=$("model").disabled=$("attach").disabled=true;
  $("send").textContent="■";$("send").setAttribute("aria-label","Stop response");
  delete current.quote;
  current.files = [];
  const previous = current.messages.at(-1);
  const sentQuestion = {role:"user",text,attachments,quote:quote?.text,carried:carried.length > 0};
  if (previous?.failed && previous.text === text) current.messages.pop();
  current.messages.push(sentQuestion);
  $("question").value = "";
  const run={id:crypto.randomUUID(),controller:new AbortController(),start:performance.now(),stage:"Submitting your question"};
  active=run;
  const tick=async()=>{
    if(active!==run)return;
    showActivity(run);
    if(run.polling)return;
    run.polling=true;
    try{
      const r=await api("activity/"+run.id); const data=await r.json();
      if(active!==run)return;
      if(data.stage)run.stage=data.stage;
      showActivity(run);
    }catch{}finally{run.polling=false;}
  };
  notice("");
  $("activity").hidden = false;
  showActivity(run);
  draw(); $("scroll").scrollTop=$("scroll").scrollHeight;
  const timer=setInterval(tick,450);
  try {
    const body={request_id:run.id,text,selected_text:quote?.text,model:current.model,files:attachments,history:history.map(({role,text})=>({role,text}))};
    const data = {...await streamAnswer(body, run, $("messages"), $("scroll")), answeredAt:Date.now(), modelChoice:current.model};
    if (data.details?.no_sources && !attachments.length && !quote) {
      const earlier = recalledAnswer(text, history, true);
      if (earlier) {
        const note = "I couldn’t verify a fresh answer. Earlier in this chat, Wesla answered:";
        data.text = note + "\n\n" + earlier.text;
        data.html = "<p>" + note + "</p>" + earlier.html;
        data.sources = earlier.sources;
      }
    }
    current.messages.push(data); notice(""); save();
    if (spokenReplies.checked && !document.body.classList.contains("settings-open") && !run.stopping) readReply(data, null);
  } catch(e) {
    if (run.stopping) {
      current.messages.pop();
      if (previous?.failed && previous.text === text) current.messages.push(previous);
    } else {
      sentQuestion.failed = true;
    }
    current.files = draftFiles;
    if (quote) current.quote = quote;
    $("question").value = text;
    if (!run.stopping) save();
    notice(run.stopping?"Response stopped.":e.message);
  }
  finally {clearInterval(timer);$("activity").hidden=true;active=null;busy=false; $("send").textContent="↑";$("send").setAttribute("aria-label","Send message");
    $("new").disabled=$("model").disabled=$("attach").disabled=false; draw(); $("scroll").scrollTop=run.scrollPosition ?? $("scroll").scrollHeight;}
}
$("composer").onsubmit=e=>{e.preventDefault();if(busy)stop();else send($("question").value);};
$("question").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send(e.target.value);}};
$("download").onclick=()=>downloadMenu("Download conversation",{messages:current.messages},"wesla-chat");
$("new").onclick=()=>{stopVoice();closeSideChat();if(location.hash!=="#chat")location.hash="chat";current=fresh();$("question").value="";notice("");draw();if(innerWidth<=750)document.body.classList.add("closed");$("question").focus();};
$("toggle").onclick=()=>document.body.classList.toggle("closed");
// the logo goes home: the start screen of a new chat (the current chat stays in Recent chats)
$("home").onclick=e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.button)return;e.preventDefault();$("new").click();setTimeout(()=>$("question").focus());};
let installedModels = [];
function openPicker(open) {
  open = open && !$("model").disabled;
  if (open && $("models").hidden) refreshModels();
  $("models").hidden = !open;
  $("model").setAttribute("aria-expanded",String(open));
}
// a cloud model is "cloud:<provider>:<model>"; show it as "<model> · <provider>"
const CLOUD_NAMES = {openai:"OpenAI", anthropic:"Anthropic", gemini:"Gemini", groq:"Groq", openrouter:"OpenRouter",
  mistral:"Mistral", deepseek:"DeepSeek", xai:"xAI", together:"Together"};
function modelLabel(name) {
  const m = /^cloud:([^:]+):(.+)$/.exec(name || "");
  return m ? m[2] + " · " + (CLOUD_NAMES[m[1]] || m[1]) : name;
}
function renderPicker() {
  icon($("model"),"Select model · "+(current.model ? modelLabel(current.model) : "Auto"),"picker");
  $("models").replaceChildren(...["",...installedModels].map(name=>{
    const selected = name === (current.model||"");
    const choice = button(name ? modelLabel(name) : "Auto · WESLA",()=>{
      current.model=name;
      if(current.messages.length)save();
      renderPicker();openPicker(false);$("model").focus();
    });
    choice.setAttribute("aria-pressed",String(selected));
    return choice;
  }));
  if(busy)openPicker(false);
}
const picker=$("picker");
picker.onpointerenter=e=>{if(e.pointerType==="mouse")openPicker(true);};
picker.onpointerleave=()=>{if(!$("models").contains(document.activeElement))openPicker(false);};
$("model").onclick=e=>openPicker(e.detail && matchMedia("(hover:hover)").matches ? true : $("models").hidden);
picker.onkeydown=e=>{
  if(e.key==="Escape"){openPicker(false);$("model").focus();e.preventDefault();}
  if(e.key==="ArrowDown"||e.key==="ArrowUp"){
    e.preventDefault();openPicker(true);
    const options=[...$("models").children], index=options.indexOf(document.activeElement);
    const next=index<0?(e.key==="ArrowDown"?0:options.length-1):(index+(e.key==="ArrowDown"?1:-1)+options.length)%options.length;
    options[next]?.focus();
  }
};
picker.onfocusout=e=>{if(!picker.contains(e.relatedTarget))openPicker(false);};
document.addEventListener("pointerdown",e=>{
  if(!picker.contains(e.target))openPicker(false);
  const menu = document.querySelector(".artifact-menu[open]");
  if (menu && !menu.contains(e.target)) menu.open = false;
});
document.querySelectorAll(".suggest button").forEach(b=>b.onclick=()=>{
  endDictation();
  if (b.dataset.upload) { $("question").value=b.dataset.upload; if(!busy&&!uploading)$("fileInput").click(); }
  else $("question").value=b.dataset.prompt;
  growComposer(); $("question").focus();
});
function growComposer(){const t=$("question");t.style.height="auto";t.style.height=Math.min(t.scrollHeight,200)+"px";}
$("question").addEventListener("input",growComposer);
async function loadOverview(){
  try{
    const data=await (await api("overview")).json();
    const answers=data.answers?.total||0, facts=data.facts||0;
    if(!answers&&!facts)return;
    const line=$("memory-line");
    if(!line)return;
    line.textContent="Wesla remembers "+answers.toLocaleString()+(answers===1?" answer":" answers")+" and "+facts.toLocaleString()+(facts===1?" checked fact":" checked facts")+" so far.";
    line.hidden=false;
  }catch{}
}
loadOverview();
if(innerWidth<=750)document.body.classList.add("closed");
draw();
let loadingModels = false;
async function refreshModels() {
  if (loadingModels) return;
  loadingModels = true;
  try {
    const response = await api("models");
    const models = await response.json();
    if (JSON.stringify(models) !== JSON.stringify(installedModels)) {
      installedModels = models;
      renderPicker();
    }
  } catch {
    notice("Could not load the models. Reopen the picker to try again.");
  } finally {
    loadingModels = false;
  }
}
refreshModels();

// ---------- keyboard shortcuts ----------
const SHORTCUTS = [
  ["New chat", ["Ctrl","Shift","O"]],
  ["Attach files or a photo", ["Ctrl","U"]],
  ["Search chats", ["Ctrl","K"]],
  ["Focus the message box", ["/"]],
  ["Copy the last answer", ["Ctrl","Shift","C"]],
  ["Show or hide the sidebar", ["Ctrl","B"]],
  ["Dictate a message: start or finish", ["Ctrl","M"]],
  ["Memory & training", ["Ctrl","Shift","M"]],
  ["Settings", ["Ctrl",","]],
  ["Stop the answer, or close a pop-up", ["Esc"]],
  ["Send the message", ["Enter"]],
  ["New line", ["Shift","Enter"]],
  ["Show these shortcuts", ["Ctrl","/"]],
];
function showShortcuts() {
  const box = modal("Keyboard shortcuts");
  const list = make("dl", null, "shortcut-list");
  for (const [label, keys] of SHORTCUTS) {
    const keysCell = make("dd");
    keysCell.append(...keys.map(k => make("kbd", k)));
    list.append(make("dt", label), keysCell);
  }
  box.append(list, make("p", "You can also drag files onto the window, or paste a screenshot into the message box."));
}
$("shortcuts").onclick = showShortcuts;
// Wesla may run with no window, so it is stopped from here.
function confirmQuit() {
  const box = modal("Quit Wesla?");
  box.append(make("p", "Wesla stops on this computer, along with any program or download it is running. " +
                       "Your chats stay in this browser. Start it again from the Start menu or with Start-WESLA.cmd."));
  const quit = button("Quit Wesla", async () => {
    quit.disabled = true;
    try { await api("quit", {}); }
    catch (e) { quit.disabled = false; box.append(make("p", "Wesla didn't stop: " + e.message)); return; }
    $("dialog").close();
    const page = make("div", null, "stopped");
    page.append(make("h1", "Wesla has stopped"),
                make("p", "Start it again from the Start menu or with Start-WESLA.cmd, then reload this page."));
    document.body.replaceChildren(page);
    document.title = "Wesla has stopped";
  }, "action quit-confirm");
  const row = make("div", null, "dialog-actions");
  const cancel = button("Cancel", () => $("dialog").close(), "action");
  row.append(cancel, quit);
  box.append(row);
  cancel.focus();                                   // Enter keeps Wesla running
}
$("quit").onclick = confirmQuit;
function copyLastAnswer() {
  const last = current.messages.findLast(m => m.role === "assistant");
  if (!last) { notice("There is no answer to copy yet."); return; }
  navigator.clipboard.writeText(textWithSources(last)).then(() => notice("Last answer copied."), () => notice("Copying is blocked in this browser."));
}
document.addEventListener("keydown", e => {
  const typing = e.target.closest?.("input, textarea, select, [contenteditable]");
  const mod = e.ctrlKey || e.metaKey;
  const key = e.key.toLowerCase();
  const run = action => { e.preventDefault(); action(); };
  if ($("dialog").open && !(mod && key === "/")) return;          // Esc and outside clicks handle pop-ups
  if (key === "escape" && busy && !e.defaultPrevented && !previewState && !sideChat) return run(stop);
  if (mod && e.shiftKey && key === "o") return run(() => $("new").click());
  if (mod && !e.shiftKey && key === "u") return run(() => $("attach").click());
  if (mod && !e.shiftKey && key === "k") return run(() => {
    document.body.classList.remove("closed"); $("chat-search").focus(); $("chat-search").select();
  });
  if (mod && !e.shiftKey && key === "b") return run(() => $("toggle").click());
  if (mod && e.shiftKey && key === "c") return run(copyLastAnswer);
  if (mod && e.shiftKey && key === "m") return run(() => { location.hash = "memory"; });
  if (mod && !e.shiftKey && !e.altKey && key === "m") return run(toggleDictation);
  if (mod && key === ",") return run(() => { location.hash = "settings"; });
  if (mod && key === "/") return run(() => $("dialog").open ? $("dialog").close() : showShortcuts());
  if (!typing && !mod && !e.altKey && key === "/") return run(() => {
    if (location.hash && location.hash !== "#chat") location.hash = "chat";
    $("question").focus();
  });
}, {capture: true});   // runs before the Esc handlers that close panels, so Esc closes a panel or stops, not both
// On a phone the sidebar covers the chat: tapping anywhere outside it closes it, like the other pop-ups.
document.addEventListener("pointerdown", e => {
  if (innerWidth > 750 || document.body.classList.contains("closed")) return;
  if (!$("sidebar").contains(e.target) && !$("toggle").contains(e.target) && !$("dialog").open) document.body.classList.add("closed");
});
initRunner();
