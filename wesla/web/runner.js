"use strict";
// Code from answers: name each block as a file, run it, preview web pages, download projects.
// Loaded before chat.js; everything here runs on demand, after chat.js has defined its helpers.

const LANGUAGES = {
  py: "python", python: "python", python3: "python", js: "javascript", javascript: "javascript", node: "javascript",
  mjs: "javascript", jsx: "javascript", ts: "typescript", typescript: "typescript", tsx: "typescript", java: "java",
  html: "html", htm: "html", css: "css", json: "json", md: "markdown", markdown: "markdown", cs: "csharp",
  csharp: "csharp", c: "c", cpp: "cpp", "c++": "cpp", go: "go", rust: "rust", rs: "rust", php: "php", rb: "ruby",
  ruby: "ruby", r: "r", lua: "lua", pl: "perl", perl: "perl", dart: "dart", kt: "kotlin", kotlin: "kotlin", swift: "swift",
  sql: "sql", xml: "xml", yaml: "yaml", yml: "yaml", toml: "toml", txt: "text", text: "text",
  sh: "shell", bash: "shell", shell: "shell", console: "shell", powershell: "shell", ps1: "shell", cmd: "shell", bat: "shell",
};
const EXTENSION = {python: "py", javascript: "js", typescript: "ts", java: "java", html: "html", css: "css", json: "json",
  markdown: "md", csharp: "cs", c: "c", cpp: "cpp", go: "go", rust: "rs", php: "php", ruby: "rb", sql: "sql", r: "R",
  lua: "lua", perl: "pl", dart: "dart",
  xml: "xml", yaml: "yml", toml: "toml"};
const RUNS = new Set(["python", "javascript", "typescript", "java", "html", "c", "cpp", "go", "rust", "csharp", "php", "ruby",
  "r", "lua", "perl", "dart", "sql", "shell"]);
// a file name ends at its extension: "st.selectbox" or "st.write(" is code, not a file called st.select
const FILE_NAME = /([\w@-][\w.@-]*(?:\/[\w.@-]+)*\.[A-Za-z][\w]{0,5})(?![\w(@-])/;
const DATA_FILE = /\.(txt|csv|tsv|ini|cfg|conf|env|lock|svg|toml|xml|ya?ml|json|md|sql|gradle|properties|mod|sum)$/i;
const FIRST_LINE_NAME = /^\s*(?:\/\/|#|\/\*|<!--|--|;|%)\s*(?:file(?:name)?:\s*)?([\w.@-]+(?:\/[\w.@-]+)*\.[A-Za-z]\w{0,5})\s*(?:\*\/|-->)?\s*$/i;

function sameLanguage(a, b) {
  const family = l => ({typescript: "javascript", c: "cpp", text: "", shell: ""})[l] ?? l;
  return a === b || (family(a) && family(a) === family(b));
}

function languageOfName(name) {
  const ext = name.split(".").pop().toLowerCase();
  return LANGUAGES[ext] || (ext === "htm" ? "html" : "");
}

// Fenced blocks of an answer as files, in order. Names come from the fence, a first-line comment,
// a heading or bold name just above the block, or what index.html links to.
function codeFiles(text) {
  const blocks = [];
  const fence = /(^|\n)([ \t]*)(`{3,}|~{3,})([^\n`]*)\n([\s\S]*?)\n[ \t]*\3[ \t]*(?=\n|$)/g;
  let match, end = 0;
  while ((match = fence.exec(text || ""))) {
    const info = match[4].trim(), content = match[5];
    const before = text.slice(Math.max(0, match.index - 160), match.index).split("\n").filter(Boolean).slice(-2).join("\n");
    let [lang = "", ...rest] = info.split(/\s+/);
    let name = "";
    const fromInfo = (lang.includes(".") ? lang : rest.join(" ")).match(FILE_NAME);
    if (lang.includes(".")) { name = lang; lang = languageOfName(lang); }
    else if (fromInfo) name = fromInfo[1];
    if (!name) { const m = content.split("\n", 1)[0].match(FIRST_LINE_NAME); if (m) name = m[1]; }
    if (!name) {
      const m = before.match(/(?:\*\*|`|#+\s*|^\s*(?:file|filename)\s*:\s*)([\w.@-]+(?:\/[\w.@-]+)*\.[A-Za-z]\w{0,5})(?![\w(@-])/im);
      if (m && (languageOfName(m[1]) || DATA_FILE.test(m[1]))) name = m[1];
    }
    // the fence's language wins over a name that says something else ("Save as `index.html`" above Python code)
    const fenced = LANGUAGES[lang.toLowerCase()] || "";
    if (name && fenced && fenced !== "text" && fenced !== "shell" && !sameLanguage(fenced, languageOfName(name))) name = "";
    let language = (fenced && fenced !== "text" ? fenced : "") || (name ? languageOfName(name) : "") || fenced || "text";
    // a short block of commands to type ("streamlit run app.py", "pip install x") is not a file, whatever is written above it
    if ((!lang || language === "shell") && !DATA_FILE.test(name) && content.trim().split("\n").length <= 4 &&
        /^\s*(?:\$\s*)?(?:pip3?|python3?|py|npm|npx|yarn|pnpm|node|streamlit|uvicorn|flask|cd|git|mkdir|java|javac|go|cargo|dotnet|gcc|g\+\+|php|ruby|gem|winget|choco|brew|apt|curl|rustc|Rscript|lua|perl|dart|bash|sh)[ \t]+\S/i.test(content)) {
      language = "shell"; name = "";
    }
    blocks.push({name, language, content});
    end = match.index + match[0].length;
  }
  const rest = (text || "").slice(end);
  const open = rest.match(/(^|\n)[ \t]*(`{3,}|~{3,})([^\n`]*)\n([\s\S]+)$/);
  if (open && !/\n[ \t]*(`{3,}|~{3,})[ \t]*$/.test(open[4])) {
    let [lang = ""] = open[3].trim().split(/\s+/);
    const named = lang.includes(".") ? lang : (open[3].match(FILE_NAME) || [])[1] || "";
    blocks.push({name: named, language: LANGUAGES[(lang.includes(".") ? languageOfName(lang) : lang).toLowerCase()] || (named ? languageOfName(named) : "") || "text",
                 content: open[4], cut: true});
  }
  // names that index.html (or any page) links to, for unnamed CSS and JavaScript blocks
  const pages = blocks.filter(b => b.language === "html").map(b => b.content).join("\n");
  const linked = {css: [...pages.matchAll(/<link[^>]+href=["']([^"':]+\.css)["']/gi)].map(m => m[1]),
                  javascript: [...pages.matchAll(/<script[^>]+src=["']([^"':]+\.m?js)["']/gi)].map(m => m[1])};
  const used = new Set(blocks.map(b => b.name).filter(Boolean));
  const hasPage = blocks.some(b => b.language === "html");
  for (const block of blocks) {
    if (block.name) continue;
    if (block.language === "shell" || block.language === "text") continue;   // commands to type, not files
    let name = "";
    if (linked[block.language]) name = linked[block.language].find(n => !used.has(n)) || "";
    if (!name) {
      if (block.language === "html") name = used.has("index.html") ? "page" + (used.size + 1) + ".html" : "index.html";
      else if (block.language === "css") name = "style.css";
      else if (block.language === "javascript") name = hasPage ? "script.js" : "index.js";
      else if (block.language === "python") name = "main.py";
      else if (block.language === "java") name = (block.content.match(/public\s+(?:final\s+)?class\s+(\w+)/) || [, "Main"])[1] + ".java";
      else if (block.language === "json" && /"(?:dependencies|scripts)"\s*:/.test(block.content)) name = "package.json";
      else if (block.language === "markdown") name = "README.md";
      else if (block.language === "csharp") name = "Program.cs";
      else if (block.language === "php") name = "index.php";
      else if (EXTENSION[block.language]) name = "main." + EXTENSION[block.language];
    }
    if (!name) continue;
    if (used.has(name)) { const dot = name.lastIndexOf("."); let i = 2; while (used.has(name.slice(0, dot) + i + name.slice(dot))) i++; name = name.slice(0, dot) + i + name.slice(dot); }
    block.name = name;
    used.add(name);
  }
  return blocks;
}

// The files to run for answer `index`: its own files, plus files of the earlier project it edits:
// files its page links to, or, for an edit that resends only some files (just style.css, or just
// app.py of a two-file program), the rest of that project. An answer with no files of its own, or
// a new project in another language, never takes files from earlier answers.
function projectFiles(messages, index) {
  const own = codeFiles(messages[index].text).filter(b => b.name);
  if (!own.length) return [];
  const files = new Map(own.map(b => [b.name, b]));
  const wanted = new Set();
  for (const b of own) {
    if (b.language === "html") for (const m of b.content.matchAll(/(?:href|src)=["']([^"':#?]+)["']/gi)) wanted.add(m[1].replace(/^\.\//, ""));
  }
  const web = new Set(["html", "css", "javascript", "typescript", "json"]);
  const family = l => web.has(l) ? "web" : l;
  const ownFamilies = new Set(own.filter(b => b.language !== "markdown").map(b => family(b.language)));
  for (let i = index - 1; i >= 0 && i >= index - 12; i--) {
    const m = messages[i];
    if (m.role !== "assistant" || !m.text?.includes("```")) continue;
    const earlier = codeFiles(m.text).filter(b => b.name);
    if (!earlier.length) continue;
    // the most recent earlier project is the one being edited, if it is the same kind of code and shares a file
    const sameKind = earlier.some(b => ownFamilies.has(family(b.language)));
    const shares = earlier.some(b => files.has(b.name) || wanted.has(b.name));
    if (sameKind && (shares || wanted.size)) {
      for (const b of earlier) if (!files.has(b.name) && (wanted.has(b.name) || shares)) files.set(b.name, b);
    }
    break;
  }
  return [...files.values()];
}

function runnableEntry(files) {
  // a page first, then a program, and a SQL file or shell script only when there is nothing else
  return files.find(f => f.language === "html") || files.find(f => RUNS.has(f.language) && !["css", "sql", "shell"].includes(f.language)) ||
    files.find(f => RUNS.has(f.language) && f.language !== "css");
}

// Called by chat.js after an answer's Markdown is rendered.
function decorateCode(content, m, index) {
  if (m.role !== "assistant" || !m.text?.includes("```")) return null;
  const blocks = codeFiles(m.text);
  const shown = [...content.querySelectorAll(".code-block")];
  shown.forEach((block, i) => {
    const file = blocks[i];
    if (!file) return;
    const label = block.querySelector(".code-toolbar span");
    if (label && file.name) { label.textContent = file.name; label.title = file.language; label.classList.add("code-file"); }
    if (file.name && RUNS.has(file.language) && file.language !== "css") {
      const run = button(file.language === "html" ? "Preview" : "Run", () => openRunner(m, index, file.name), "code-run");
      run.title = file.language === "html" ? "Show this page with its CSS and JavaScript" : "Run this file";
      label?.after(run);
    }
  });
  const files = projectFiles(current.messages, index);
  const entry = runnableEntry(files);
  if (!entry && files.length < 2) return null;
  const bar = make("div", null, "code-actions");
  if (entry) bar.append(button(entry.language === "html" ? "▶ Preview webpage" : "▶ Run code", () => openRunner(m, index, entry.name), "primary-action"));
  if (files.length >= 2 || m.route === "code") bar.append(button("Download project (.zip)", () => downloadProject(files, m), "action"));
  bar.append(make("span", files.length + (files.length === 1 ? " file" : " files") + ": " + files.map(f => f.name).join(", "), "code-actions-files"));
  if (files.some(f => f.cut)) bar.append(make("span", "This answer was cut off, so " + files.find(f => f.cut).name + " is incomplete. Ask WESLA to continue or try again.", "code-actions-warning"));
  return bar;
}

function projectName(m, files) {
  const asked = current.messages[current.messages.indexOf(m) - 1]?.text || "";
  const words = asked.toLowerCase().replace(/[^a-z0-9 ]+/g, " ").split(/\s+/)
    .filter(w => w.length > 2 && !/^(create|make|build|write|generate|using|with|and|the|for|please|code|give|full|that|this|want|need|html|css|javascript|python)$/.test(w));
  return (words.slice(0, 4).join("-") || files[0]?.name.split(".")[0] || "wesla-project").slice(0, 60);
}

async function downloadProject(files, m) {
  const name = projectName(m, files);
  const r = await api("project/zip", {name, files: files.map(({name, content}) => ({name, content}))});
  const link = make("a");
  link.href = URL.createObjectURL(await r.blob());
  link.download = name + ".zip";
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 4000);
  notice("Downloaded " + name + ".zip.");
}

// ---------- files WESLA made: pictures, decks, documents, sheets ----------
const KIND_LABEL = {image: "PNG image", pptx: "PowerPoint", docx: "Word", pdf: "PDF", xlsx: "Excel"};

function decorateCreations(m) {
  if (!m.creations?.length) return null;
  const wrap = make("div", null, "creations");
  for (const item of m.creations) {
    if (item.kind === "image") {
      const figure = make("figure", null, "creation-image");
      const img = make("img"); img.src = item.url; img.alt = m.details?.prompt || item.name; img.loading = "lazy";
      const bar = make("figcaption");
      const save = make("a", "Download", "action"); save.href = item.url; save.download = item.name;
      bar.append(make("span", item.name), save);
      figure.append(img, bar);
      wrap.append(figure);
      continue;
    }
    const card = make("div", null, "creation-card " + item.kind);
    const label = make("span", null, "file-card-label");
    label.append(make("strong", item.name), make("small", (KIND_LABEL[item.kind] || item.kind) + " · " + Math.max(1, Math.round(item.size / 1024)) + " KB"));
    const save = make("a", "Download", "action"); save.href = item.url; save.download = item.name;
    const view = button(item.kind === "pptx" ? "View slides" : item.kind === "xlsx" ? "View sheet" : "View", () => openViewer(item), "primary-action");
    card.append(make("span", item.kind.toUpperCase(), "file-card-icon"), label, view, save);
    wrap.append(card);
  }
  return wrap;
}

// ---------- the viewer: made files inside WESLA ----------
async function openViewer(item) {
  closePreview?.();
  closeSideChat?.();
  if (runnerState?.result?.mode === "server") stopServer();
  const state = runnerState = {viewer: item, tab: "pages"};
  $("runner").hidden = false;
  document.body.classList.add("runner-open");
  $("runner-again").hidden = $("runner-zip").hidden = true;
  $("runner-title").textContent = item.name;
  $("runner-info").textContent = (KIND_LABEL[item.kind] || item.kind) + " · " + Math.max(1, Math.round(item.size / 1024)) + " KB";
  $("runner-tabs").replaceChildren();
  const body = $("runner-body");
  body.replaceChildren(make("p", item.kind === "pptx" ? "Drawing the slides… (a few seconds the first time)" :
    item.kind === "docx" ? "Drawing the pages… (a few seconds the first time)" : "Opening…", "runner-wait"));
  let shown;
  try {
    const r = await fetch(item.url + "/preview");
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "WESLA couldn't open this file (" + r.status + ")");
    shown = await r.json();
  } catch (error) {
    if (runnerState === state) body.replaceChildren(make("div", error.message, "runner-error"));
    return;
  }
  if (runnerState !== state) return;
  body.replaceChildren();
  const actions = make("div", null, "viewer-actions");
  const save = make("a", "Download " + item.name, "primary-action"); save.href = item.url; save.download = item.name;
  actions.append(save);
  if (item.kind === "pdf") { const open = make("a", "Open in a new tab", "runner-open-tab"); open.href = item.url + "?view=1"; open.target = "_blank"; open.rel = "noopener"; actions.append(open); }
  if (shown.kind === "pages") {
    const word = item.kind === "pptx" ? "Slide" : "Page";
    $("runner-info").textContent += " · " + shown.pages.length + " " + word.toLowerCase() + (shown.pages.length === 1 ? "" : "s");
    const list = make("div", null, "viewer-pages " + item.kind);
    shown.pages.forEach((url, i) => {
      const figure = make("figure", null, "viewer-page");
      const img = make("img"); img.src = url; img.alt = word + " " + (i + 1); img.loading = i < 3 ? "eager" : "lazy";
      figure.append(img, make("figcaption", word + " " + (i + 1) + " of " + shown.pages.length));
      list.append(figure);
    });
    body.append(list, actions);
  } else if (shown.kind === "sheets") {
    for (const sheet of shown.sheets) {
      body.append(make("h3", sheet.name, "viewer-sheet-name"));
      const wrap = make("div", null, "viewer-table"), table = make("table");
      sheet.rows.forEach((row, i) => {
        const tr = make("tr");
        row.forEach(cell => tr.append(make(i === 0 ? "th" : "td", cell)));
        table.append(tr);
      });
      wrap.append(table);
      body.append(wrap);
    }
    body.append(actions);
  } else {
    if (shown.note) body.append(make("p", shown.note, "runner-hint"));
    shown.sections.forEach((section, i) => {
      const card = make("section", null, "viewer-text");
      card.append(make("h3", section.title || (item.kind === "pptx" ? "Slide " + (i + 1) : "")));
      const ul = make("ul");
      section.lines.forEach(line => ul.append(make("li", line)));
      card.append(ul);
      body.append(card);
    });
    body.append(actions);
  }
  body.scrollTop = 0;
}

// Put first in a previewed page: tells the panel about the page's errors (the frame can't reach WESLA otherwise).
const PAGE_ERRORS = "<script>(function(){var send=function(t){try{parent.postMessage({wesla:'page-error',text:String(t).slice(0,600)},'*')}catch(e){}};" +
  "addEventListener('error',function(e){if(e.message)send(e.message+(e.lineno?' (line '+e.lineno+')':''))});" +
  "addEventListener('unhandledrejection',function(e){var r=e.reason;send('Unhandled promise rejection: '+(r&&(r.stack||r.message)||r))});" +
  "var ce=console.error;console.error=function(){var a=[].slice.call(arguments).map(String).join(' ');if(!/^Warning:/.test(a))send(a);return ce.apply(console,arguments)};" +
  "})();</script>";

function pageError(event) {
  const state = runnerState;
  if (!state || state.result?.mode !== "preview" || event.data?.wesla !== "page-error") return;
  const frame = $("runner-body").querySelector("iframe.runner-frame");
  if (!frame || event.source !== frame.contentWindow) return;
  const errors = state.result.pageErrors ||= [];
  if (errors.includes(event.data.text) || errors.length >= 8) return;
  errors.push(event.data.text);
  let card = $("runner-body").querySelector(".runner-fix");
  if (!card) { card = fixCard(state.result); frame.before(card); }
  card.querySelector("span").textContent = "This page has " + (errors.length === 1 ? "an error" : errors.length + " errors") + ": " + errors[0].slice(0, 160);
}

// The entry page with its own CSS and JavaScript inlined, and a <base> pointing at the run folder
// for images, other pages and data files. (Some browsers, the Claude app's pane among them,
// refuse a sandboxed frame that loads a URL, but accept the same page given inline.)
function pageDocument(result, files) {
  const byName = new Map(files.map(f => [f.name.replace(/^\.\//, ""), f.content]));
  const folder = result.entry.includes("/") ? result.entry.slice(0, result.entry.lastIndexOf("/") + 1) : "";
  const local = href => {
    if (/^(?:[a-z]+:|\/\/|#|data:)/i.test(href)) return null;
    const parts = [];
    for (const part of (folder + href.split(/[?#]/)[0]).split("/")) {
      if (part === "..") parts.pop(); else if (part && part !== ".") parts.push(part);
    }
    return byName.get(parts.join("/")) ?? null;
  };
  const guard = text => text.replace(/<\/(style|script)/gi, "<\\/$1");
  let html = byName.get(result.entry) || "";
  html = html.replace(/<link\b[^>]*?\bhref=["']([^"']+)["'][^>]*>/gi, (tag, href) => {
    const css = /stylesheet/i.test(tag) ? local(href) : null;
    return css == null ? tag : "<style>/* " + href + " */\n" + guard(css) + "\n</style>";
  });
  html = html.replace(/<script\b([^>]*?)\bsrc=["']([^"']+)["']([^>]*)>\s*<\/script>/gi, (tag, before, src, after) => {
    const js = local(src);
    return js == null ? tag : "<script" + before + after + ">/* " + src + " */\n" + guard(js) + "\n</script>";
  });
  const base = '<base href="' + location.origin + "/api/run/" + result.run_id + "/files/" + folder + '">' + PAGE_ERRORS;
  return /<head[^>]*>/i.test(html) ? html.replace(/<head[^>]*>/i, m => m + base) : base + html;
}

// ---------- the output panel ----------
let runnerState = null;

function openRunner(m, index, entry) {
  closePreview?.();
  closeSideChat?.();
  const files = projectFiles(current.messages, index);
  if (runnerState?.result?.mode === "server") stopServer();
  runnerState = {m, files, entry, tab: "console", stdin: runnerState?.stdin || ""};
  $("runner-again").hidden = $("runner-zip").hidden = false;
  $("runner").hidden = false;
  document.body.classList.add("runner-open");
  $("runner-title").textContent = entry;
  $("runner-info").textContent = files.length + (files.length === 1 ? " file" : " files");
  runCode();
}

// ---------- fixing errors ----------
const ERROR_SIGNS = /Traceback \(most recent call last\)|Uncaught app execution|\b\w*(?:Error|Exception)\b[:\s]|error(?:\[E\d+\])?:|panic:|Segmentation fault|SyntaxError|ReferenceError|TypeError/;

// The error to send for fixing, or "" when nothing went wrong (or the user stopped the program).
function errorText(result) {
  if (!result || result.stopped) return "";
  if (result.mode === "server") {        // from the first traceback on; the rest of a long log is noise
    const text = result.stdout || "";
    if (!ERROR_SIGNS.test(text)) return "";
    const at = text.search(/Uncaught app execution|Traceback \(most recent call last\)/);
    return (at >= 0 ? text.slice(at) : text).slice(0, 2500);
  }
  if (result.mode === "preview") return (result.pageErrors || []).join("\n").slice(0, 2500);
  if (result.mode === "install") return result.error || "";
  if (result.mode !== "run") return "";
  const output = (result.stderr || "").trim() || (result.stdout || "").trim();
  if (result.timed_out) return (output.slice(-1500) + "\n(It kept running without finishing and was stopped: maybe an endless loop.)").trim();
  if (result.exit_code !== 0 && result.exit_code != null) return output.slice(-2500) || "It stopped with exit code " + result.exit_code + " and printed nothing.";
  if (ERROR_SIGNS.test(result.stderr || "")) return result.stderr.slice(-2500);   // finished, but printed an error
  return "";
}

function fixCard(result, text) {
  const card = make("div", null, "runner-fix");
  card.append(make("span", text || "This code hit an error. WESLA can read the error and send corrected code."),
    button("Fix this error", () => fixError(result), "primary-action"));
  return card;
}

function fixError(result) {
  const state = runnerState, error = errorText(result);
  if (!state || !error) return;
  if (!current.messages.includes(state.m)) { notice("Open the chat this code came from, then try again."); return; }
  const fence = "\n```\n" + error.trim() + "\n```\n";
  const message =
    result.mode === "preview" ? "The webpage " + state.entry + " shows these errors in the browser:" + fence +
      "Find the cause, fix it, and send the full corrected files." :
    result.mode === "install" ? "Installing the packages " + result.needs.join(", ") + " for " + state.entry + " failed:" + fence +
      "Change the code so it only uses packages that exist and install on Windows (or none), and send the full corrected files." :
    "I ran " + state.entry + " and got this error:" + fence + "Find the cause, fix it, and send the full corrected files.";
  closeRunner();
  send(message);
}

// ---------- live programs: output as it comes, input typed while they run ----------
function appendChunks(out, chunks) {
  const stick = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
  for (const [stream, text] of chunks) {
    const cls = {out: "runner-stdout", err: "runner-stderr", in: "runner-stdin"}[stream] || "runner-stdout";
    const last = out.lastElementChild;
    if (last?.classList.contains(cls)) last.textContent += text;
    else out.append(make("span", text, cls));
  }
  if (stick) out.scrollTop = out.scrollHeight;
  $("runner-body").scrollTop = $("runner-body").scrollHeight;
}

function showLive(result) {
  const state = runnerState, body = $("runner-body");
  body.replaceChildren();
  const meta = make("p", null, "runner-meta runner-live-meta");
  meta.append(make("span", "● Running", "runner-live"), make("span", " · when it asks for something, type it below and press Enter"));
  const out = make("pre", null, "runner-console runner-live-console");
  appendChunks(out, state.chunks);
  if (!state.chunks.length) out.append(make("span", "(no output yet)", "runner-empty"));
  const form = make("form", null, "runner-live-input");
  const field = make("input");
  field.placeholder = "Type the program's input and press Enter";
  field.autocomplete = "off"; field.spellcheck = false;
  field.setAttribute("aria-label", "Input for the running program");
  const sendButton = make("button", "Send", "primary-action"); sendButton.type = "submit";
  const end = button("End input", () => liveInput(state, "", true), "action");
  end.title = "Close the program's input (Ctrl+D), for programs that read until the input ends";
  form.append(field, sendButton, end, button("Stop", () => stopLive(state), "action"));
  form.onsubmit = event => { event.preventDefault(); liveInput(state, field.value); field.value = ""; };
  field.onkeydown = event => { if (event.key === "d" && event.ctrlKey) { event.preventDefault(); liveInput(state, "", true); } };
  field.onpaste = event => {         // pasting several lines sends each one, as a terminal does
    const text = event.clipboardData.getData("text");
    if (!text.includes("\n")) return;
    event.preventDefault();
    for (const line of text.replace(/\r/g, "").replace(/\n$/, "").split("\n")) liveInput(state, line);
  };
  body.append(meta, out, form);
  state.liveOut = out;
  field.focus();
}

async function liveInput(state, text, end = false) {
  if (state.result?.mode !== "live") return;
  await api("run/" + state.result.run_id + "/input", {text, end}).catch(e => notice(e.message));
  pollLive(state, 60);
}

async function stopLive(state) {
  if (state.result?.mode !== "live") return;
  await api("run/" + state.result.run_id + "/stop", {}).catch(() => {});
  pollLive(state, 60);
}

function pollLive(state, delay = 300) {
  clearTimeout(state.poll);
  state.poll = setTimeout(async () => {
    if (runnerState !== state || state.result?.mode !== "live") return;
    try {
      const status = await (await api("run/" + state.result.run_id + "/live?since=" + state.chunks.length)).json();
      if (runnerState !== state || state.result?.mode !== "live") return;
      if (status.gone) {
        state.result = {...state.result, mode: "run", stdout: "", stderr: "", exit_code: null, stopped: true, seconds: 0,
          hint: "This run ended. Press Run again to start it again."};
        return showRunner(state.result);
      }
      if (status.chunks.length) {
        state.chunks.push(...status.chunks);
        if (state.tab === "console" && state.liveOut?.isConnected) {
          state.liveOut.querySelector(".runner-empty")?.remove();
          appendChunks(state.liveOut, status.chunks);
        }
      }
      if (!status.running && status.result) {
        state.result = status.result;
        return showRunner(status.result);
      }
    } catch {}
    pollLive(state);
  }, delay);
}

async function stopServer() {
  const state = runnerState;
  if (state?.result?.mode !== "server") return;
  clearInterval(state.poll);
  await api("run/" + state.result.run_id + "/stop", {}).catch(() => {});
  state.result = {...state.result, mode: "run", stderr: "", hint: "The app was stopped. Press Run again to start it again.", exit_code: 0, seconds: 0};
  if (runnerState === state) { state.tab = "console"; showRunner(state.result); }
}

function pollServer(state) {
  clearInterval(state.poll);
  state.poll = setInterval(async () => {
    if (runnerState !== state || state.result?.mode !== "server") return clearInterval(state.poll);
    try {
      const status = await (await api("run/" + state.result.run_id + "/server")).json();
      state.result.stdout = status.log;
      if (errorText(state.result) && !state.fixShown && state.tab !== "logs" && $("runner-body").querySelector(".runner-server-bar")) {
        state.fixShown = true;
        $("runner-body").querySelector(".runner-server-bar").after(fixCard(state.result));
      }
      if (!status.running) {
        clearInterval(state.poll);
        state.result = {...state.result, mode: "run", stderr: status.log, stdout: "", exit_code: 1, seconds: 0, hint: "The app stopped. Its output above says why."};
        state.tab = "console"; showRunner(state.result);
      } else if (state.tab === "logs") showRunner(state.result);
    } catch {}
  }, 3000);
}

function closeRunner() {
  if (!runnerState) return;
  if (runnerState.result?.mode === "server") stopServer();
  if (runnerState.result?.mode === "live") { clearTimeout(runnerState.poll); api("run/" + runnerState.result.run_id + "/stop", {}).catch(() => {}); }
  runnerState = null;
  $("runner").hidden = true;
  document.body.classList.remove("runner-open");
  $("runner-body").replaceChildren();
  $("question").focus();
}

function runnerTabs(result) {
  const tabs = $("runner-tabs");
  tabs.replaceChildren();
  const names = result.mode === "preview" ? ["preview", "files"] : result.mode === "server" ? ["preview", "logs", "files"] : ["console", "files"];
  if (["needs"].includes(result.mode)) return;
  if (!names.includes(runnerState.tab)) runnerState.tab = names[0];
  for (const name of names) {
    const tab = button({console: "Console", preview: result.mode === "server" ? "App" : "Preview", logs: "Logs", files: "Files"}[name], () => {
      runnerState.tab = name; showRunner(result);
    }, "runner-tab");
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", String(runnerState.tab === name));
    tabs.append(tab);
  }
}

async function runCode() {
  const state = runnerState, body = $("runner-body");
  if (["server", "live"].includes(state.result?.mode)) { clearTimeout(state.poll); clearInterval(state.poll); api("run/" + state.result.run_id + "/stop", {}).catch(() => {}); }
  state.result = null;
  body.replaceChildren(make("p", "Running " + state.entry + "… (web apps take a few seconds to start)", "runner-wait"));
  $("runner-again").disabled = true;
  try {
    const r = await api("run", {files: state.files.map(({name, content}) => ({name, content})), entry: state.entry, live: true});
    const result = await r.json();
    if (runnerState !== state) return;
    state.result = result;
    state.chunks = result.mode === "live" ? [...result.chunks] : [];
    showRunner(result);
    if (result.mode === "server") pollServer(state);
    if (result.mode === "live") pollLive(state);
  } catch (error) {
    if (runnerState !== state) return;
    body.replaceChildren(make("div", error.message, "runner-error"));
    $("runner-tabs").replaceChildren();
  } finally {
    $("runner-again").disabled = false;
  }
}

function showRunner(result) {
  const state = runnerState, body = $("runner-body");
  runnerTabs(result);
  body.replaceChildren();
  if (result.mode === "needs" && result.toolchain) {
    const chain = result.toolchain, card = make("div", null, "runner-needs");
    card.append(make("strong", "To run this, WESLA needs " + chain.name),
      make("p", "It isn't on this computer yet. WESLA can install it with winget (" + chain.size + ", package " + chain.winget +
        "). Installing accepts that package's licence, and Windows may ask you to allow it. It takes a few minutes, once."));
    const actions = make("div", null, "runner-needs-actions");
    actions.append(button("Install " + chain.name.replace(/^the /, "") + " and run", () => installToolchain(result), "primary-action"),
      button("Cancel", closeRunner, "action"));
    card.append(actions);
    body.append(card);
    return;
  }
  if (result.mode === "needs") {
    const card = make("div", null, "runner-needs");
    card.append(make("strong", "This program needs " + (result.needs.length === 1 ? "a package" : result.needs.length + " packages")),
      make("p", result.needs.join(", ")),
      make("p", "WESLA installs them into its own code folder, not your system's. They come from " +
        ({python: "PyPI", go: "the Go module proxy", ruby: "RubyGems", java: "Maven Central", rust: "crates.io",
          csharp: "NuGet", r: "CRAN"}[result.language] || "npm") + "; check the names look right before installing."));
    const actions = make("div", null, "runner-needs-actions");
    actions.append(button("Install and run", () => installPackages(result), "primary-action"), button("Cancel", closeRunner, "action"));
    card.append(actions);
    body.append(card);
    return;
  }
  if (result.mode === "live" && state.tab !== "files") return showLive(result);
  if (state.tab === "files") {
    for (const f of state.files) {
      const item = make("details", null, "runner-file");
      item.append(make("summary", f.name), make("pre", f.content));
      body.append(item);
    }
    return;
  }
  if (result.mode === "server") {
    if (state.tab === "logs") {
      const out = make("pre", result.stdout || "(no output yet)", "runner-console");
      body.append(make("p", "Live output of the running app; it updates every few seconds.", "runner-meta"));
      if (errorText(result)) body.append(fixCard(result));
      body.append(out);
      return;
    }
    const top = make("div", null, "runner-server-bar");
    const open = make("a", result.url, "runner-open-tab"); open.href = result.url; open.target = "_blank"; open.rel = "noopener";
    top.append(make("span", "● Running " + (result.kind === "node-server" ? "server" : result.kind.replace("python-server", "app")), "runner-live"),
      open, button("Stop", () => stopServer(), "action"));
    const frame = make("iframe", null, "runner-frame");
    frame.title = "Running app"; frame.src = result.url;
    body.append(top);
    state.fixShown = Boolean(errorText(result));
    if (state.fixShown) body.append(fixCard(result));
    body.append(frame);
    return;
  }
  if (result.mode === "preview") {
    const frame = make("iframe", null, "runner-frame");
    // no allow-same-origin: the page can't reach WESLA's data or API
    frame.setAttribute("sandbox", "allow-scripts allow-forms allow-modals allow-popups");
    frame.title = "Preview of " + result.entry;
    result.pageErrors = [];
    frame.srcdoc = pageDocument(result, state.files);
    const open = make("a", "Open in a new tab", "runner-open-tab");
    open.href = result.preview; open.target = "_blank"; open.rel = "noopener";
    body.append(frame, open);
    return;
  }
  const meta = make("p", null, "runner-meta");
  meta.textContent = (result.stopped ? "Stopped" : result.timed_out ? "Stopped (too long)" : result.exit_code === 0 ? "Finished" :
    "Exited with code " + result.exit_code) + " in " + result.seconds + " s · " + result.language;
  meta.classList.toggle("failed", !result.stopped && result.exit_code !== 0);
  const out = make("pre", null, "runner-console");
  if (result.transcript?.length) appendChunks(out, result.transcript);      // a live run: output and what was typed, in order
  else {
    if (result.stdout) out.append(make("span", result.stdout, "runner-stdout"));
    if (result.stderr) out.append(make("span", result.stderr, "runner-stderr"));
  }
  if (!out.childElementCount) out.append(make("span", "(no output)", "runner-empty"));
  body.append(meta, out);
  if (result.hint) body.append(make("p", result.hint, "runner-hint"));
  if (errorText(result)) body.append(fixCard(result, result.timed_out ? "It never finished. WESLA can look at the code and send a fixed version." : ""));
  for (const name of result.outputs || []) {
    const url = "/api/run/" + result.run_id + "/files/" + name;
    if (/\.(png|jpe?g|gif|svg)$/i.test(name)) {
      const img = make("img", null, "runner-image"); img.src = url; img.alt = name; body.append(img);
    } else {
      const link = make("a", "Open " + name, "runner-output-file"); link.href = url; link.target = "_blank"; link.rel = "noopener"; body.append(link);
    }
  }
}

async function installPackages(result) {
  const state = runnerState, body = $("runner-body");
  body.replaceChildren(make("p", "Installing " + result.needs.join(", ") + "… This can take a few minutes the first time.", "runner-wait"));
  try {
    const r = await api("run/install", {language: result.language === "typescript" ? "javascript" : result.language, packages: result.needs});
    const done = await r.json();
    if (runnerState !== state) return;
    if (!done.ok) {
      const output = (done.stderr || done.stdout || "").slice(-3000);
      body.replaceChildren(make("div", "Installing failed. The package name may be wrong, or it has no build for this computer.", "runner-error"),
        fixCard({mode: "install", needs: result.needs, error: output.slice(-1500)}, "WESLA can change the code to use packages that install here."),
        make("pre", output, "runner-console"));
      return;
    }
    notice("Installed " + result.needs.join(", ") + ".");
    runCode();
  } catch (error) {
    body.replaceChildren(make("div", error.message, "runner-error"));
  }
}

async function installToolchain(result) {
  const state = runnerState, body = $("runner-body"), chain = result.toolchain;
  body.replaceChildren(make("p", "Installing " + chain.name + "… This takes a few minutes. If Windows asks for permission, allow it.", "runner-wait"));
  try {
    const done = await (await api("run/install", {language: result.language, toolchain: true})).json();
    if (runnerState !== state) return;
    if (!done.ok) {
      body.replaceChildren(make("div", "Installing " + chain.name + " didn't finish. The output below says why.", "runner-error"),
        make("pre", ((done.stdout || "") + "\n" + (done.stderr || "")).trim().slice(-3000), "runner-console"));
      return;
    }
    notice("Installed " + chain.name + ".");
    runCode();
  } catch (error) {
    body.replaceChildren(make("div", error.message, "runner-error"));
  }
}

function initRunner() {
  window.addEventListener("message", pageError);
  $("runner-close").onclick = closeRunner;
  $("runner-again").onclick = () => runnerState?.files && runCode();
  $("runner-zip").onclick = () => runnerState?.files && downloadProject(runnerState.files, runnerState.m);
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && runnerState && !$("dialog").open) closeRunner();
  });
  // drag the left edge to resize the panel
  const handle = $("runner-resize");
  handle.onpointerdown = event => {
    handle.setPointerCapture(event.pointerId);
    const move = e => { $("runner").style.width = Math.min(Math.max(window.innerWidth - e.clientX, 320), window.innerWidth * 0.8) + "px"; };
    handle.onpointermove = move;
    handle.onpointerup = () => { handle.onpointermove = null; };
  };
}
