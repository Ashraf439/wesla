"use strict";
// The Setup page (first run) and Settings › Models: download and delete Ollama models, choose which model
// does what, add cloud models with an API key (kept in the system's credential store), pictures and skills.
(() => {
const GB = n => n < 0.95 ? Math.round(n * 1000) + " MB" : (n >= 10 ? Math.round(n) : Math.round(n * 10) / 10) + " GB";
const ROLE_LABELS = {
  base: ["Everyday answers", "The default model. WESLA's learning attaches to it, so it must be on this computer."],
  chat: ["Careful answers", "Used for health questions, documents and files."],
  code: ["Code", "Writes, fixes and explains programs."],
  vision: ["Photos and screenshots", "Reads pictures, screenshots and medicine packs."],
};
let status = null;
const jobs = new Map();          // id -> job view, while downloads run
let polling = false;

async function load() {
  status = await (await api("setup/status")).json();
  return status;
}
const localNames = () => (status?.ollama.models || []).map(m => m.name).filter(n => !n.startsWith("wesla-col"));
const cloudNames = () => status.cloud.filter(p => p.key).flatMap(p => p.models.map(m => "cloud:" + p.id + ":" + m));
const isInstalled = name => localNames().some(n => n === name || n === name + ":latest");

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node[k] = v;
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.filter(c => c != null));
  return node;
}

// ---------- downloads ----------
function track(job) {
  jobs.set(job.id, job);
  drawJobs();
  if (!polling) poll();
}
async function poll() {
  polling = true;
  try {
    while ([...jobs.values()].some(j => j.status === "running")) {
      await new Promise(r => setTimeout(r, 1000));
      for (const job of [...jobs.values()].filter(j => j.status === "running")) {
        try { jobs.set(job.id, await (await api("jobs/" + job.id)).json()); }
        catch { jobs.set(job.id, {...job, status: "failed", error: "WESLA stopped while this was downloading."}); }
        const now = jobs.get(job.id);
        if (now.status !== "running") finished(now);
      }
      drawJobs();
    }
  } finally { polling = false; }
}
async function finished(job) {
  if (job.status === "done") notice(job.message || job.title + ": done");
  await load().catch(() => {});
  if (typeof refreshModels === "function") refreshModels();
  redraw();
}
async function control(job, action) {
  const now = await (await api("jobs/" + job.id + "/" + action, {})).json();
  jobs.set(job.id, now);
  drawJobs();
  if (action === "resume") { if (!polling) poll(); }
  else if (action === "cancel" || action === "pause") {
    // the download stops within a second or two; keep watching until it has
    if (!polling) poll();
  }
}
function jobRow(job) {
  const pct = job.percent;
  const bar = el("progress", {max: 100, "aria-label": job.title});
  if (pct != null) bar.value = pct;
  const size = job.total > 1e6 ? GB(job.done / 2 ** 30) + " of " + GB(job.total / 2 ** 30) + " · " : "";
  const detail = job.status === "failed" ? job.error
    : job.status === "done" || job.status === "cancelled" ? (job.message || "Done")
    : size + (job.message || "");
  const buttons = el("span", {class: "job-buttons"});
  if (job.status === "running" && job.can_pause) buttons.append(button("Pause", () => control(job, "pause"), "action"));
  if (job.status === "paused") buttons.append(button("Resume", () => control(job, "resume"), "action primary"));
  if (job.status === "failed") buttons.append(button("Try again", () => control(job, "resume"), "action"));
  if (["running", "paused", "failed"].includes(job.status)) buttons.append(button("Cancel", () => control(job, "cancel"), "action"));
  return el("li", {class: "job " + job.status},
    el("span", {class: "job-title", text: job.title + (job.status === "paused" ? " (paused)" : "")}),
    ["running", "paused"].includes(job.status) ? bar : el("span"),
    buttons, el("span", {class: "job-detail", text: detail}));
}
function drawJobs() {
  for (const box of document.querySelectorAll(".job-list")) {
    const shown = [...jobs.values()].filter(j => ["running", "paused"].includes(j.status) || Date.now() - (j.seen ||= Date.now()) < 120000);
    box.replaceChildren(...shown.map(jobRow));
    box.hidden = !shown.length;
  }
}
async function start(path, body = {}) {
  const job = await (await api(path, body)).json();
  track(job);
  return job;
}

// ---------- Ollama ----------
function ollamaBlock() {
  const o = status.ollama;
  if (o.running) return null;
  const box = el("div", {class: "setup-callout"});
  if (!o.installed) {
    box.append(el("p", {text: "Ollama isn't installed. It runs the AI models on this computer and is free (about 1 GB)."}),
      el("div", {class: "setup-actions"},
        button("Install Ollama", () => start("ollama/install"), "action primary"),
        el("a", {href: "https://ollama.com/download", target: "_blank", rel: "noopener", text: "Or download it yourself"})));
  } else {
    box.append(el("p", {text: "Ollama is installed but not running."}),
      button("Start Ollama", async () => {
        notice("Starting Ollama…");
        const r = await (await api("ollama/start", {})).json();
        notice(r.running ? "Ollama is running." : "Ollama didn't start. Open the Ollama app from the Start menu.");
        await load(); redraw();
      }, "action primary"));
  }
  return box;
}
function downloadBox() {
  const list = "ollama-names";
  const input = el("input", {type: "text", list, placeholder: "Model name, e.g. gemma3:4b", "aria-label": "Ollama model name",
    spellcheck: "false", autocomplete: "off"});
  const options = el("datalist", {id: list}, ...status.suggestions.map(s => el("option", {value: s.name, text: s.why})));
  const go = async () => {
    const name = input.value.trim();
    if (!/^[\w./:@-]+$/.test(name)) { notice("Type a model name from ollama.com/library, like qwen2.5:7b."); return; }
    await start("ollama/pull", {name});
    input.value = "";
  };
  input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go(); } };
  return el("div", {class: "pull-box"}, input, options, button("Download", go, "action primary"),
    el("p", {class: "settings-note"}, "Any model from ", el("a", {href: "https://ollama.com/library", target: "_blank", rel: "noopener", text: "ollama.com/library"}),
      " works. A model needs a little more than its size in free memory" +
      (status.computer.gpu ? " (on the graphics card, " + GB(status.computer.gpu.vram_gb || status.ram_gb) + ", to run fast)." : ".")));
}
function installedTable() {
  const models = status.ollama.models.filter(m => !m.name.startsWith("wesla-col"));
  if (!models.length) return el("p", {text: status.ollama.running ? "No models yet. Download one below." : ""});
  const roleOf = name => Object.entries(status.roles).filter(([, m]) => m === name).map(([r]) => ROLE_LABELS[r][0].toLowerCase());
  return el("table", {class: "model-table"},
    el("thead", {}, el("tr", {}, el("th", {text: "Model"}), el("th", {text: "Size"}), el("th", {text: ""}))),
    el("tbody", {}, ...models.map(m => el("tr", {},
      el("td", {text: m.name}), el("td", {text: GB(m.size)}),
      el("td", {class: "model-actions"}, roleOf(m.name).length ? el("span", {class: "badge", text: "in use"}) : null,
        button("Delete", async () => {
          const uses = roleOf(m.name);
          const warn = uses.length ? "\n\nWESLA uses it for " + uses.join(", ") + ". Another model on this computer takes over." : "";
          if (!confirm("Delete " + m.name + " (" + GB(m.size) + ") from this computer? This removes it completely; you can download it again later." + warn)) return;
          const r = await (await api("ollama/delete", {name: m.name})).json();
          const moved = Object.entries(r.moved || {}).map(([role, name]) => ROLE_LABELS[role][0] + " now uses " + name);
          notice("Deleted " + m.name + "." + (moved.length ? " " + moved.join("; ") + "." : ""));
          await load(); redraw(); if (typeof refreshModels === "function") refreshModels();
        }, "action danger"))))));
}
function rolesBlock() {
  const local = localNames(), cloud = cloudNames();
  const rows = Object.entries(ROLE_LABELS).map(([role, [label, help]]) => {
    const current = status.roles[role];
    const choices = role === "base" ? local : [...local, ...cloud];
    if (current && !choices.includes(current)) choices.unshift(current);
    const select = el("select", {id: "role-" + role, "aria-describedby": "role-help-" + role},
      ...choices.map(n => el("option", {value: n, text: modelLabel(n) + (isInstalled(n) || n.startsWith("cloud:") ? "" : " (not downloaded)")})));
    select.value = current;
    select.onchange = async () => {
      try {
        status.roles = await (await api("setup/roles", {roles: {[role]: select.value}})).json();
        notice(label + ": " + modelLabel(select.value));
      } catch (e) { notice(e.message); select.value = current; }
    };
    return el("div", {class: "role-row"}, el("label", {for: select.id, text: label}), select,
      el("span", {class: "settings-note", id: "role-help-" + role, text: help}));
  });
  return el("div", {class: "roles"}, ...rows,
    el("p", {class: "settings-note", text: "The model picker under the message box can also pick a model for one chat."}));
}

// ---------- cloud ----------
function cloudBlock() {
  return el("div", {class: "cloud-list"}, ...status.cloud.map(p => {
    const details = el("details", {class: "cloud-provider"});
    const state = p.key === "environment" ? "Key from " + p.env : p.key ? "Key saved" : "No key";
    details.append(el("summary", {}, el("span", {text: p.name}), el("span", {class: "badge" + (p.key ? " on" : ""), text: state + (p.models.length ? " · " + p.models.length + " in picker" : "")})));
    const keyInput = el("input", {type: "password", autocomplete: "off", spellcheck: "false", placeholder: p.key ? "Paste a new key to replace it" : "Paste your " + p.name + " API key", "aria-label": p.name + " API key"});
    const models = el("div", {class: "cloud-models"});
    const saveKey = async () => {
      const key = keyInput.value.trim();
      if (!key) { notice("Paste the key first."); return; }
      notice("Checking the key with " + p.name + "…");
      const r = await (await api("cloud/" + p.id + "/key", {key})).json();
      keyInput.value = "";
      notice("Key saved for " + p.name + ". " + r.models.length + " models available.");
      await load(); redraw(p.id, r.models);
    };
    keyInput.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); saveKey(); } };
    details.append(
      el("p", {class: "settings-note"}, "The key is kept in this computer's credential store (Windows Credential Manager), not in WESLA's files, and is sent only to " + p.name + ". ",
        el("a", {href: p.keys, target: "_blank", rel: "noopener", text: "Get a key"})),
      el("div", {class: "pull-box"}, keyInput, button("Save key", saveKey, "action primary"),
        p.key === "saved" ? button("Remove key", async () => {
          if (!confirm("Remove the " + p.name + " key from this computer?")) return;
          await api("cloud/" + p.id + "/key", {key: ""});
          notice("Removed the " + p.name + " key."); await load(); redraw();
        }, "action") : null),
      models);
    details.ontoggle = () => { if (details.open && p.key && !models.childElementCount) showCloudModels(p, models); };
    details.dataset.provider = p.id;
    return details;
  }));
}
async function showCloudModels(p, box, known) {
  box.replaceChildren(el("p", {class: "settings-note", text: "Loading " + p.name + "'s models…"}));
  let names = known;
  try { names ||= await (await api("cloud/" + p.id + "/models")).json(); }
  catch (e) { box.replaceChildren(el("p", {class: "settings-note", text: e.message})); return; }
  const chosen = new Set(p.models);
  const filter = el("input", {type: "search", placeholder: "Filter " + names.length + " models", "aria-label": "Filter models"});
  const list = el("div", {class: "cloud-model-list"});
  const draw = () => {
    const q = filter.value.toLowerCase();
    const shown = names.filter(n => !q || n.toLowerCase().includes(q)).sort((a, b) => chosen.has(b) - chosen.has(a)).slice(0, 80);
    list.replaceChildren(...shown.map(n => {
      const box = el("input", {type: "checkbox"});
      box.checked = chosen.has(n);
      box.onchange = async () => {
        box.checked ? chosen.add(n) : chosen.delete(n);
        await api("cloud/" + p.id + "/chosen", {models: [...chosen]});
        p.models = [...chosen];
        notice(box.checked ? n + " is in the model picker." : n + " was taken out of the model picker.");
        if (typeof refreshModels === "function") refreshModels();
      };
      return el("label", {class: "check"}, box, el("span", {text: n}));
    }));
  };
  filter.oninput = draw;
  draw();
  box.replaceChildren(el("p", {class: "settings-note", text: "Tick the models to show in the model picker:"}), filter, list);
}

// ---------- this computer ----------
// WESLA reads the processor, memory, graphics card and free disk, and suggests the models that run well on them.
function computerBlock() {
  const c = status.computer;
  return el("div", {class: "computer"},
    el("dl", {class: "computer-specs"}, ...c.lines.flatMap(([label, text]) => [el("dt", {text: label}), el("dd", {text})])),
    ...status.advice.notes.map(n => el("p", {class: "settings-note", text: n})));
}
function suggestedBlock() {
  const picks = status.advice.models.filter(m => m.recommended);
  const missing = picks.filter(m => !isInstalled(m.name));
  const size = missing.reduce((s, m) => s + m.size, 0);
  return el("div", {}, computerBlock(),
    ...picks.map(m => el("div", {class: "option-row"},
      el("div", {}, el("strong", {text: m.name}),
        el("span", {class: "settings-note", text: " " + ROLE_LABELS[m.role][0] + " · " + GB(m.size) + " · " + m.why})),
      isInstalled(m.name) ? el("span", {class: "badge on", text: "on this computer"})
        : button("Download", () => start("ollama/pull", {name: m.name}), "action"))),
    missing.length > 1 ? el("div", {class: "setup-actions"}, button("Download the suggested models (" + GB(size) + ")", async () => {
      for (const m of missing) await start("ollama/pull", {name: m.name});
      await chooseRoles(missing.map(m => m.name));
    }, "action primary")) : null);
}

// ---------- pictures and skills ----------
function picturesBlock() {
  const pic = status.pictures;
  const have = pic.best ? "Hyper-SD SDXL is ready." : pic.fallback ? "SDXS-512 is ready." : "No picture model yet: WESLA can't make pictures.";
  return el("div", {}, el("p", {text: have}),
    ...Object.entries(pic.models).map(([id, m]) => {
      const ready = id === "hyper-sd" ? pic.best : pic.fallback;
      return el("div", {class: "option-row"},
        el("div", {}, el("strong", {text: m.name}), el("span", {class: "settings-note", text: " " + GB(m.size) + " · " + m.why + (status.ram_gb && status.ram_gb + 1 < m.ram ? " Needs about " + m.ram + " GB of memory." : "")})),
        ready ? el("span", {class: "badge on", text: "ready"}) : button("Download", () => start("pictures/" + id, {}), "action"));
    }));
}
function skillsBlock() {
  const input = el("input", {type: "text", placeholder: "github.com/owner/repo, or owner/repo", "aria-label": "GitHub repository with skills",
    spellcheck: "false", autocomplete: "off"});
  const add = async () => {
    const repo = input.value.trim();
    if (!repo) { notice("Paste a GitHub repository first."); return; }
    await start("skills/add", {repo});
    input.value = "";
  };
  input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); add(); } };
  const rows = status.skill_repos.filter(r => r.skills || !r.builtin || r.removed).map(r => el("tr", {class: r.removed ? "removed" : ""},
    el("td", {}, el("a", {href: r.url, target: "_blank", rel: "noopener", text: r.repo})),
    el("td", {text: r.removed ? "removed" : r.skills + (r.skills === 1 ? " skill" : " skills")}),
    el("td", {class: "model-actions"}, r.builtin ? el("span", {class: "badge", text: "built in"}) : null,
      r.removed ? button("Add back", () => start("skills/add", {repo: r.repo}), "action") :
      button("Remove", async () => {
        const why = r.builtin ? " They are built in: WESLA won't download them again unless you add them back here." : "";
        if (!confirm("Remove the skills from " + r.repo + "?" + why)) return;
        await api("skills/remove", {repo: r.repo});
        notice("Removed the skills from " + r.repo + ".");
        await load(); redraw();
      }, "action danger"))));
  return el("div", {},
    el("div", {class: "option-row"},
      el("div", {}, el("strong", {text: status.skills ? status.skills + " skills ready" : "No skills yet"}),
        el("span", {class: "settings-note", text: " Guides WESLA follows when a question or a coding request fits one. " +
          "The built-in ones download by themselves; remove any you don't want."})),
      button(status.skills ? "Update all" : "Download", () => start("skills/download", {}), "action")),
    rows.length ? el("table", {class: "model-table"}, el("tbody", {}, ...rows)) : null,
    el("h4", {class: "small-heading", text: "Add skills from GitHub"}),
    el("div", {class: "pull-box"}, input, button("Add skills", add, "action primary"),
      el("p", {class: "settings-note", text: "Any public repository with skills: folders with a SKILL.md file. WESLA keeps only their text " +
        "(no programs) and uses them from then on. You can also ask in chat: \u201cinstall the skills from github.com/owner/repo\u201d. " +
        "Add only repositories you trust: WESLA follows what a skill says."})));
}

// ---------- the pages ----------
function settingsPage() {
  const box = $("model-settings");
  const section = (title, ...body) => el("section", {class: "settings-block"}, el("h3", {text: title}), ...body);
  box.replaceChildren(
    el("ul", {class: "job-list", hidden: true}),
    ...(ollamaBlock() ? [ollamaBlock()] : []),
    section("This computer", suggestedBlock()),
    section("Which model does what", rolesBlock()),
    section("Models on this computer", installedTable(), status.ollama.running ? downloadBox() : null),
    section("Cloud models", el("p", {class: "settings-note", text: "Use a model from a cloud provider with your own API key. Questions you send to a cloud model leave this computer."}), cloudBlock()),
    section("Pictures", picturesBlock()),
    section("Skills", skillsBlock()));
  drawJobs();
}
function setupPage() {
  const body = $("setup-body");
  const fits = new Set(status.recommended);
  const total = () => [...body.querySelectorAll("input[data-size]:checked")].reduce((s, b) => s + +b.dataset.size, 0);
  const goButton = el("button", {type: "button", class: "action primary big"});
  const update = () => { const t = total(); goButton.textContent = t ? "Download " + GB(t) : "Nothing to download"; goButton.disabled = !t; };
  const choice = (key, title, size, why, checked, ready, warn, fit, readyText) => {
    const box = el("input", {type: "checkbox", "data-key": key, "data-size": ready ? 0 : size});
    box.checked = !ready && checked; box.disabled = ready; box.onchange = update;
    return el("label", {class: "setup-choice" + (ready ? " ready" : "") + (fit ? " fit-" + fit : "")}, box,
      el("span", {class: "choice-text"}, el("strong", {text: title}), el("span", {text: why}),
        warn ? el("span", {class: "choice-fit", text: warn}) : null),
      el("span", {class: "choice-size", text: ready ? readyText || "Ready" : GB(size)}));
  };
  const ram = status.ram_gb;
  const model = m => choice("ollama:" + m.name, m.name, m.size, ROLE_LABELS[m.role][0] + ". " + m.why, fits.has(m.name),
    isInstalled(m.name), isInstalled(m.name) ? "" : m.note, m.fit, "On this computer");
  const all = status.advice.models;
  const runs = all.filter(m => !fits.has(m.name) && ["fast", "slow"].includes(m.fit));
  const tooBig = all.filter(m => !fits.has(m.name) && !["fast", "slow"].includes(m.fit));
  const pics = status.pictures;
  const picture = Object.entries(pics.models).map(([id, m]) => choice("picture:" + id, m.name, m.size + (id === "hyper-sd" ? 1.3 : 0), m.why,
    false, id === "hyper-sd" ? pics.best : pics.fallback, ram && ram + 1 < m.ram ? "Needs about " + m.ram + " GB of memory." : ""));
  const skillsBusy = status.jobs.some(j => j.kind === "skills" && ["running", "paused"].includes(j.status));
  const skills = choice("skills", "Built-in skills", 0.01, "Guides WESLA follows when it writes code, designs pages or makes slides. " +
    "They download by themselves; remove any later in Settings.", !status.skills, status.skills > 0 || skillsBusy, "", "",
    skillsBusy ? "Downloading" : "Ready");
  goButton.onclick = async () => {
    const picked = [...body.querySelectorAll("input[data-key]:checked")].map(b => b.dataset.key);
    goButton.disabled = true;
    try {
      for (const key of picked) {
        if (key.startsWith("ollama:")) await start("ollama/pull", {name: key.slice(7)});
        else if (key.startsWith("picture:")) await start("pictures/" + key.slice(8), {});
        else if (key === "skills") await start("skills/download", {});
      }
      await chooseRoles(picked.filter(k => k.startsWith("ollama:")).map(k => k.slice(7)));
      notice("Downloading. You can start chatting: each model works once it's downloaded.");
    } finally { update(); }
  };
  body.replaceChildren(
    el("p", {class: "setup-lead", text: "WESLA runs on this computer: your questions and files stay here. It checked this computer " +
      "and ticked the models that suit it. You decide: untick any, or tick others."}),
    ...(ollamaBlock() ? [ollamaBlock()] : []),
    el("h2", {text: "This computer"}), computerBlock(),
    el("h2", {text: "Language models"}), el("div", {class: "setup-choices"}, ...all.filter(m => fits.has(m.name)).map(model)),
    runs.length ? el("h3", {class: "small-heading", text: "Other models that run on this computer"}) : null,
    runs.length ? el("div", {class: "setup-choices"}, ...runs.map(model)) : null,
    tooBig.length ? el("details", {class: "too-big"}, el("summary", {text: "Too big for this computer (" + tooBig.length + ")"}),
      el("div", {class: "setup-choices"}, ...tooBig.map(model))) : null,
    el("p", {class: "settings-note"}, "Want another model, or a cloud model with an API key? Add it later in ", el("a", {href: "#settings", text: "Settings › Models"}), "."),
    el("h2", {text: "Pictures (optional)"}), el("div", {class: "setup-choices"}, ...picture),
    el("h2", {text: "Skills"}), el("div", {class: "setup-choices"}, skills),
    el("ul", {class: "job-list", hidden: true}),
    el("div", {class: "setup-actions"}, goButton,
      button("Start chatting", async () => {
        await api("setup/roles", {roles: {}, setup_done: true});
        location.hash = "chat";
      }, "action")));
  update();
  if (!status.ollama.running) goButton.title = "Install or start Ollama first";
  drawJobs();
}
// After the first downloads: each role gets the best picked model for it (unless one is already set and installed).
async function chooseRoles(names) {
  const roles = {};
  for (const s of status.suggestions) {
    if (!names.includes(s.name) || (status.roles[s.role] && isInstalled(status.roles[s.role]))) continue;
    if (!roles[s.role]) roles[s.role] = s.name;
  }
  // everyday answers need some local model: the first one picked, when the default isn't there
  if (!roles.base && names.length && !isInstalled(status.roles.base) && !names.includes(status.roles.base)) roles.base = names[0];
  if (Object.keys(roles).length) status.roles = await (await api("setup/roles", {roles, setup_done: true})).json();
  else await api("setup/roles", {roles: {}, setup_done: true});
}
let shownPage = "";
function redraw(openProvider, models) {
  if (!status) return;
  if (shownPage === "setup") setupPage();
  if (shownPage === "settings") {
    settingsPage();
    if (openProvider) {
      const d = document.querySelector('.cloud-provider[data-provider="' + openProvider + '"]');
      const p = status.cloud.find(c => c.id === openProvider);
      if (d && p) { d.open = true; showCloudModels(p, d.querySelector(".cloud-models"), models); }
    }
  }
}
async function show(page) {
  shownPage = page;
  try { await load(); } catch (e) { (page === "setup" ? $("setup-body") : $("model-settings")).replaceChildren(make("p", "Couldn't load the model settings: " + e.message)); return; }
  for (const job of status.jobs) if (!jobs.has(job.id)) track(job);
  redraw();
}
window.weslaSetup = {show};
addEventListener("hashchange", () => { if (!["#settings", "#setup"].includes(location.hash)) shownPage = ""; });

// first run: no model yet and the setup page never finished, so open it
(async () => {
  try {
    await load();
    if (!status.setup_done && (!location.hash || location.hash === "#chat")) location.hash = "setup";
    else if (location.hash === "#settings" || location.hash === "#setup") show(location.hash.slice(1));
  } catch {}
})();
})();
