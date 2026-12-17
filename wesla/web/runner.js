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
// data files and page templates (an Express app's views/index.pug) are files of the project too
const DATA_FILE = /\.(txt|csv|tsv|ini|cfg|conf|env|lock|svg|toml|xml|ya?ml|json|md|sql|gradle|properties|mod|sum|pug|jade|ejs|hbs|handlebars|njk|mustache|twig|liquid|j2|jinja2?|tmpl)$/i;
const FIRST_LINE_NAME = /^\s*(?:\/\/|#|\/\*|<!--|--|;|%)\s*(?:file(?:name)?:\s*)?([\w.@-]+(?:\/[\w.@-]+)*\.[A-Za-z]\w{0,5})\s*(?:\*\/|-->)?\s*$/i;

function sameLanguage(a, b) {
  const family = l => ({typescript: "javascript", c: "cpp", text: "", shell: ""})[l] ?? l;
  return a === b || (family(a) && family(a) === family(b));
}

function languageOfName(name) {
  const ext = name.split(".").pop().toLowerCase();
  return LANGUAGES[ext] || (ext === "htm" ? "html" : "");
}

// The first line of a block of commands to type in a terminal (an optional prompt, then a command)
const COMMAND_START = new RegExp("^\\s*(?:\\$\\s+|PS[^>\\n]*>\\s*|[A-Z]:\\\\[^>\\n]*>\\s*)?(?:" +
  "(?:pip3?|python3?|py|npm|npx|yarn|pnpm|node|streamlit|uvicorn|flask|cd|git|mkdir|java|javac|go|cargo|dotnet|gcc|g\\+\\+|php|ruby|" +
  "gem|winget|choco|scoop|brew|apt|apt-get|sudo|curl|wget|rustc|Rscript|lua|perl|dart|bash|sh|ping|tracert|traceroute|nslookup|" +
  "netstat|ipconfig|ifconfig|wmic|sfc|dism|chkdsk|powercfg|tasklist|taskkill|setx|where|which|(?:Get|Set|New|Test|Invoke|Start|Stop)-\\w+)[ \\t]+\\S" +
  "|(?:systeminfo|ipconfig|tasklist|whoami|hostname|ver|vol|nvidia-smi|chkdsk|diskpart|sfc|perfmon|resmon|taskmgr|msinfo32|dxdiag|" +
  "winver|netstat|getmac|driverquery|powercfg|wmic|mem|set|path|dir|cd|ls|pwd|top|htop|free|df|uptime|uname|lscpu|lsblk|" +
  "Get-ComputerInfo|Get-Process|Get-Service|Get-Date|Get-Volume|Get-Disk|Get-NetIPAddress)\\s*$)", "im");
const SHELL_NAMES = {powershell: "PowerShell", pwsh: "PowerShell", ps1: "PowerShell", ps: "PowerShell", cmd: "Command Prompt",
  bat: "Command Prompt", batch: "Command Prompt", bash: "Bash", sh: "Bash", zsh: "Bash"};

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
    if (name && fenced && fenced !== "text" && fenced !== "shell" && !sameLanguage(fenced, languageOfName(name)) &&
        !(fenced === "html" && /\.(?:ejs|hbs|handlebars|njk|mustache|twig|liquid|j2|jinja2?)$/i.test(name))) name = "";   // an HTML template is HTML
    let language = (fenced && fenced !== "text" ? fenced : "") || (name ? languageOfName(name) : "") || fenced || "text";
    // a short block of commands to type ("streamlit run app.py", "pip install x") is not a file, whatever is written above it
    // (a block that starts with a prompt, "C:\\Users\\me>systeminfo" or "$ ls", is a terminal session, however long)
    const firstLine = content.trim().split("\n", 1)[0];
    const session = /^(?:\$\s+|PS[^>\n]*>|[A-Za-z]:\\[^>\n]*>)/.test(firstLine) && COMMAND_START.test(firstLine);
    if ((!lang || language === "shell") && !DATA_FILE.test(name) && (session || content.trim().split("\n").length <= 4 && COMMAND_START.test(content))) {
      language = "shell"; name = "";
    }
    blocks.push({name, language, content, tag: lang.toLowerCase()});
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

// a program that serves the project's pages: an Express or Flask app runs the project, and its index.html is one of its pages
const SERVES = /\.listen\(|createServer\(|Bun\.serve|Deno\.serve|\b(?:Flask|FastAPI|HTTPServer)\(|\bimport\s+(?:streamlit|gradio)\b/;

function runnableEntry(files) {
  // the server that serves the pages, else a page, then a program, and a SQL file or shell script only when there is nothing else
  const page = files.find(f => f.language === "html");
  const server = page && files.find(f => ["javascript", "typescript", "python"].includes(f.language) && SERVES.test(f.content) &&
    (f.language === "python" || /\brequire\(|^\s*import\s/m.test(f.content)));
  return server || page || files.find(f => RUNS.has(f.language) && !["css", "sql", "shell"].includes(f.language)) ||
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
    if (isCommandBlock(file)) {
      // commands to type: run them here, in the shell they're written for
      if (label) label.textContent = SHELL_NAMES[file.tag] || "Terminal";
      const run = button("▶ Run", () => runCommandBlock(m, index, file), "code-run");
      run.title = "Run in a terminal inside WESLA" + (SHELL_NAMES[file.tag] ? " (" + SHELL_NAMES[file.tag] + ")" : "");
      run.setAttribute("aria-label", "Run these commands in a terminal");
      label?.after(run);
      return;
    }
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

// What the answer says it built, before its code (or after, when it starts with code): the README's overview.
// Lines that only lead into a code block ("Install these first:") and file-name headings are left out.
function answerProse(text) {
  const parts = (text || "").split(/(?:^|\n)[ \t]*(?:`{3,}|~{3,})/);     // prose, code, prose, code...
  const tidy = part => part.split("\n")
    .filter(line => !/:\s*$/.test(line) && !/^\s*(?:#{1,6}\s*)?(?:\*\*)?`?[\w./-]+\.\w{1,6}`?(?:\*\*)?\s*$/.test(line))
    .join("\n").replace(/\n{3,}/g, "\n\n").trim();
  return (tidy(parts[0] || "") || tidy(parts[2] || "")).slice(0, 3000);
}

async function downloadProject(files, m) {
  const name = projectName(m, files);
  const request = current.messages[current.messages.indexOf(m) - 1];
  const r = await api("project/zip", {name, files: files.map(({name, content}) => ({name, content})),
    overview: answerProse(m.text), request: request?.role === "user" ? (request.text || "").slice(0, 2000) : ""});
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
  stopPanelWork();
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
  stopPanelWork();
  runnerState = {m, index, files, entry, tab: "console", stdin: runnerState?.stdin || ""};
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
  stopPanelWork();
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
  if (state.term) { clearTimeout(state.term.poll); state.term = null; }
  $("runner-title").textContent = state.entry;
  $("runner-info").textContent = state.files.length + (state.files.length === 1 ? " file" : " files");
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
      make("span", "It isn't on this computer yet. WESLA can install it with winget (" + chain.size + ", package " + chain.winget +
        "). Installing accepts that package's licence, and Windows may ask you to allow it. It takes a few minutes, once.", "runner-needs-text"));
    const install = chain.command ? () => installWithCommand(state, chain.command, "powershell") : () => installToolchain(result);
    if (chain.command) card.append(commandBlock(chain.command.split("\n"), "powershell", install));
    const actions = make("div", null, "runner-needs-actions");
    actions.append(button("Install " + chain.name.replace(/^the /, "") + " and run", install, "primary-action"),
      button("Cancel", closeRunner, "action"));
    card.append(actions);
    body.append(card);
    return;
  }
  if (result.mode === "needs") {
    body.append(needsCard(result, "Install " + (result.needs.length === 1 ? "it" : "them") + " to run the program"));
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
  if (result.needs?.length && result.command) {
    body.append(needsCard(result, "It stopped because " + (result.needs.length === 1 ? "a package isn't" : "packages aren't") + " installed"));
    return;
  }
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

const PACKAGE_SOURCES = {python: "PyPI", go: "the Go module proxy", ruby: "RubyGems", java: "Maven Central", rust: "crates.io",
  csharp: "NuGet", r: "CRAN"};

// Packages a program needs: the command to install them, with Run (it installs, then runs the program again),
// or for languages without such a command, WESLA's own installer.
function needsCard(result, heading) {
  const state = runnerState, card = make("div", null, "runner-needs");
  const source = PACKAGE_SOURCES[result.language] || "npm";
  card.append(make("strong", heading), make("p", result.needs.join(", ")));
  const actions = make("div", null, "runner-needs-actions");
  if (result.command) {
    const run = () => installWithCommand(state, result.command, result.shell || "powershell");
    card.append(make("span", "This command installs " + (result.needs.length === 1 ? "it" : "them") + " from " + source +
      " on this computer, where every program WESLA runs can use " + (result.needs.length === 1 ? "it" : "them") +
      ". Press Run: WESLA installs, then runs the program.", "runner-needs-text"),
      commandBlock(result.command.split("\n"), result.shell || "powershell", run));
    actions.append(button("▶ Install and run", run, "primary-action"), button("Cancel", closeRunner, "action"));
  } else {
    card.append(make("span", "WESLA downloads " + (result.needs.length === 1 ? "it" : "them") + " from " + source +
      " into its code folder. Check the names look right before installing.", "runner-needs-text"));
    actions.append(button("Install and run", () => installPackages(result), "primary-action"), button("Cancel", closeRunner, "action"));
  }
  card.append(actions);
  return card;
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

// ---------- the terminal: commands from answers ----------
const PROMPT_LINE = /^\s*(?:PS(?:\s+[A-Za-z]:\\[^>\n]*)?>\s?|[A-Za-z]:\\[^>\n]*>\s?|\$\s+|>\s+)/;
const PROMPTS = {powershell: "PS>", cmd: ">", bash: "$"};
let shellList = null;

function isCommandBlock(block) {
  if (block.name || block.language !== "shell" || block.cut) return false;
  return Boolean(SHELL_NAMES[block.tag]) || COMMAND_START.test(block.content) || block.content.split("\n").some(l => PROMPT_LINE.test(l));
}

// The commands of a block: lines after a prompt ("$ ", "PS C:\>") when there are any (the rest is example output).
function commandLines(text) {
  let lines = text.replace(/\r\n/g, "\n").split("\n").map(line => line.replace(/\s+$/, ""));
  const prompted = lines.filter(line => PROMPT_LINE.test(line));
  if (prompted.length) lines = prompted.map(line => line.replace(PROMPT_LINE, ""));
  while (lines.length && !lines[0].trim()) lines.shift();
  while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
  return lines;
}

// The answer's file a command starts ("node app.js", "streamlit run app.py", "javac Main.java", "npm start"), or "".
// Those run in the code runner, which opens web apps in the panel and lets you type a program's input.
function programCommand(line, files) {
  if (!files.length) return "";
  const byName = new Map();
  for (const f of files) { byName.set(f.name.toLowerCase(), f.name); byName.set(f.name.split("/").pop().toLowerCase(), f.name); }
  const file = name => byName.get(name.replace(/\\/g, "/").replace(/^\.\//, "").replace(/^["']|["']$/g, "").toLowerCase()) || "";
  const l = line.trim();
  const named = [
    /^(?:python3?|py)(?:\s+-[\w.]+)*\s+("?[\w./\\-]+\.py"?)/i, /^(?:python3?\s+-m\s+)?streamlit\s+run\s+("?[\w./\\-]+\.py"?)/i,
    /^(?:node|nodemon|bun(?:\s+run)?|deno\s+run(?:\s+-\S+)*)\s+("?[\w./\\-]+\.(?:m?js|cjs|ts)"?)/i, /^(?:npx\s+)?(?:ts-node|tsx)\s+([\w./\\-]+\.ts)/i,
    /^(?:php|ruby|Rscript|lua|perl|dart(?:\s+run)?|go\s+run|bash|sh)\s+("?[\w./\\-]+\.\w+"?)/i,
    /^(?:gcc|g\+\+|clang\+?\+?|javac|rustc|csc)\b.*?\s([\w./\\-]+\.(?:c|cpp|cc|java|rs|cs))\b/i,
    /^(?:start|open|xdg-open|explorer|Invoke-Item|ii)\s+("?[\w./\\-]+\.html?"?)/i,
  ];
  for (const pattern of named) { const m = l.match(pattern); if (m && file(m[1])) return file(m[1]); }
  let m = l.match(/^java\s+(?:-cp\s+\S+\s+)?([\w.]+)\s*$/i);
  if (m) return file(m[1].split(".").pop() + ".java");
  m = l.match(/^(?:(?:python3?|py)\s+-m\s+)?uvicorn\s+([\w.]+):\w+/i);
  if (m) return file(m[1].replace(/\./g, "/") + ".py");
  if (/^(?:python3?\s+-m\s+)?flask\s+run\b/i.test(l)) return files.find(f => /(^|\/)(app|wsgi|main)\.py$/.test(f.name))?.name || "";
  if (/^(?:npm\s+(?:start|run\s+(?:start|dev|serve))|node\s+\.)(?:\s|$)/i.test(l)) {
    // the file package.json starts, else the usual server file
    let pkg = {};
    try { pkg = JSON.parse(files.find(f => f.name === "package.json")?.content || "{}"); } catch {}
    const started = (pkg.scripts?.start || pkg.scripts?.dev || "").match(/\b(?:node|nodemon)\s+([\w./-]+\.(?:m?js|cjs))/);
    return (started && file(started[1])) || (pkg.main && file(pkg.main)) ||
      ["server.js", "app.js", "index.js", "main.js"].map(file).find(Boolean) || "";
  }
  if (/^(?:cargo\s+run|dotnet\s+run|go\s+run\s+\.)(?:\s|$)/i.test(l)) return runnableEntry(files)?.name || "";
  if (/^\.?[\\/]?(?:program|a|main|app)(?:\.exe|\.out)?$/i.test(l)) {
    return files.find(f => ["c", "cpp", "rust", "go", "csharp"].includes(f.language))?.name || "";
  }
  return "";
}

function runCommandBlock(m, index, block) {
  const files = projectFiles(current.messages, index);
  const lines = commandLines(block.content);
  const at = lines.findIndex(line => programCommand(line, files));
  if (at === 0) return openRunner(m, index, programCommand(lines[0], files));
  // install first (the lines before), then start the program in the code runner
  openTerminal({m, index, files, tag: block.tag, command: (at > 0 ? lines.slice(0, at) : lines).join("\n"),
    then: at > 0 ? programCommand(lines[at], files) : ""});
}

function openTerminal({m, index, files, tag, command, then}) {
  closePreview?.();
  closeSideChat?.();
  stopPanelWork();
  runnerState = {m, index, files, entry: then || "", tab: "terminal", term: {command, tag, shell: "", then}};
  $("runner-again").hidden = false;
  $("runner-zip").hidden = true;
  $("runner").hidden = false;
  document.body.classList.add("runner-open");
  $("runner-title").textContent = "Terminal";
  $("runner-info").textContent = "";
  startTerminal(runnerState);
}

// Install packages with a command, in the panel of the program that needs them, then run the program again.
function installWithCommand(state, command, shell) {
  state.term = {command, shell, tag: shell, after: () => { state.term = null; runCode(); }};
  $("runner-info").textContent = "Installing";
  startTerminal(state);
}

function stopPanelWork() {
  const state = runnerState;
  if (!state) return;
  if (state.result?.mode === "server") stopServer();
  if (state.result?.mode === "live") { clearTimeout(state.poll); api("run/" + state.result.run_id + "/stop", {}).catch(() => {}); }
  if (state.term) {
    clearTimeout(state.term.poll);
    if (state.term.session?.id && !state.term.done) api("terminal/" + state.term.session.id + "/stop", {}).catch(() => {});
  }
}

function commandBlock(lines, shell, run) {
  const block = make("div", null, "code-block term-block");
  const toolbar = make("div", null, "code-toolbar");
  toolbar.append(make("span", SHELL_NAMES[shell] || "Terminal"));
  if (run) { const b = button("▶ Run", run, "code-run"); b.title = "Run in a terminal inside WESLA"; toolbar.append(b); }
  toolbar.append(copyButton("Copy command", lines.join("\n")));
  const pre = make("pre");
  pre.append(make("code", lines.join("\n")));
  block.append(toolbar, pre);
  return block;
}

async function terminalTabs(state) {
  const tabs = $("runner-tabs");
  shellList ||= await api("terminal/shells").then(r => r.json()).then(d => d.shells).catch(() => []);
  if (runnerState !== state || !state.term) return;
  const label = make("label", null, "term-shell");
  const select = make("select");
  for (const s of shellList) { const option = make("option", s.label); option.value = s.id; select.append(option); }
  select.value = state.term.shell || shellList[0]?.id || "";
  select.disabled = !state.term.session && !state.term.done;
  select.onchange = () => { state.term.shell = select.value; startTerminal(state, state.term.confirmed); };
  label.append(make("span", "Shell"), select);
  tabs.replaceChildren(label, make("span", "Runs in the project's folder. pip and npm install where WESLA's programs find them.", "term-where"));
}

async function startTerminal(state, confirmed = false) {
  const term = state.term, body = $("runner-body");
  clearTimeout(term.poll);
  if (term.session?.id && !term.done) api("terminal/" + term.session.id + "/stop", {}).catch(() => {});
  Object.assign(term, {session: null, chunks: [], done: null, confirmed});
  body.replaceChildren(make("p", "Starting…", "runner-wait"));
  $("runner-again").disabled = true;
  terminalTabs(state);
  try {
    const r = await (await api("terminal", {command: term.command, shell: term.shell, tag: term.tag || "", confirmed,
      files: (state.files || []).map(({name, content}) => ({name, content}))})).json();
    if (runnerState !== state || state.term !== term) return;
    if (r.confirm) return confirmTerminal(state, r);
    Object.assign(term, {shell: r.shell, label: r.label, lines: r.lines, notes: r.notes || [], session: r, chunks: [...(r.chunks || [])]});
    if (!state.term.after) $("runner-info").textContent = r.label;
    terminalTabs(state);
    showTerminal(state);
    if (!r.id) terminalDone(state, {exit_code: 0, seconds: 0});
    else if (r.running) pollTerminal(state);
    else terminalDone(state, r);
  } catch (error) {
    if (runnerState === state) body.replaceChildren(make("div", error.message, "runner-error"));
  } finally {
    $("runner-again").disabled = false;
  }
}

function confirmTerminal(state, r) {
  const card = make("div", null, "runner-needs term-warning");
  const why = r.confirm.length > 1 ? r.confirm.slice(0, -1).join(", ") + " and " + r.confirm.at(-1) : r.confirm[0];
  card.append(make("strong", "Check this before it runs"),
    make("span", "This command " + why + ". Run it only if you meant to.", "term-warning-text"), commandBlock(r.lines, r.shell));
  const actions = make("div", null, "runner-needs-actions");
  actions.append(button("Run anyway", () => startTerminal(state, true), "primary-action term-danger"), button("Cancel", closeRunner, "action"));
  card.append(actions);
  $("runner-body").replaceChildren(card);
}

function showTerminal(state) {
  const term = state.term, body = $("runner-body");
  body.replaceChildren();
  for (const note of term.notes) body.append(make("p", note, "runner-hint term-note"));
  const out = make("pre", null, "runner-console term-console");
  for (const line of term.lines) {
    const row = make("span", null, "term-command");
    row.append(make("span", PROMPTS[term.shell] + " ", "term-prompt"), document.createTextNode(line + "\n"));
    out.append(row);
  }
  term.out = out;
  appendTerminal(out, term.chunks);
  body.append(out);
  if (term.session?.running) body.append(terminalInput(state));
  term.after_box = make("div", null, "term-after");
  body.append(term.after_box);
}

// Output as a terminal shows it: "\r" goes back to the start of the line, so a progress line redraws in place.
function appendTerminal(out, chunks) {
  const stick = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
  for (const [stream, text] of chunks) {
    const cls = {out: "runner-stdout", err: "runner-stderr", in: "runner-stdin"}[stream] || "runner-stdout";
    text.split("\r").forEach((piece, i) => {
      const last = out.lastElementChild;
      if (i > 0 && last && !last.classList.contains("term-command")) last.textContent = last.textContent.slice(0, last.textContent.lastIndexOf("\n") + 1);
      if (!piece) return;
      const tail = out.lastElementChild;
      if (tail?.classList.contains(cls)) tail.textContent += piece;
      else out.append(make("span", piece, cls));
    });
  }
  if (stick) out.scrollTop = out.scrollHeight;
  $("runner-body").scrollTop = $("runner-body").scrollHeight;
}

function terminalInput(state) {
  const term = state.term, form = make("form", null, "runner-live-input term-input");
  const field = make("input");
  field.placeholder = "Type an answer for the command and press Enter";
  field.autocomplete = "off"; field.spellcheck = false;
  field.setAttribute("aria-label", "Input for the running command");
  const send = make("button", "Send", "primary-action"); send.type = "submit";
  const say = async (text, end = false) => {
    if (!term.session?.id || term.done) return;
    await api("terminal/" + term.session.id + "/input", {text, end}).catch(e => notice(e.message));
    pollTerminal(state, 60);
  };
  form.append(field, send, button("Stop", async () => {
    if (term.session?.id && !term.done) await api("terminal/" + term.session.id + "/stop", {}).catch(() => {});
    pollTerminal(state, 60);
  }, "action"));
  form.onsubmit = event => { event.preventDefault(); say(field.value); field.value = ""; };
  field.onkeydown = event => { if (event.key === "d" && event.ctrlKey) { event.preventDefault(); say("", true); } };
  return form;
}

function pollTerminal(state, delay = 250) {
  const term = state.term;
  clearTimeout(term.poll);
  term.poll = setTimeout(async () => {
    if (runnerState !== state || state.term !== term || !term.session?.id || term.done) return;
    try {
      const s = await (await api("terminal/" + term.session.id + "?since=" + term.chunks.length)).json();
      if (runnerState !== state || state.term !== term) return;
      if (s.gone) return terminalDone(state, {exit_code: null, stopped: true});
      if (s.chunks.length) {
        term.chunks.push(...s.chunks);
        if (term.out?.isConnected) appendTerminal(term.out, s.chunks);
      }
      if (!s.running) return terminalDone(state, s);
    } catch {}
    pollTerminal(state, 400);
  }, delay);
}

function terminalDone(state, s) {
  const term = state.term, box = term.after_box || $("runner-body");
  term.done = s;
  $("runner-body").querySelector(".term-input")?.remove();
  terminalTabs(state);
  const ok = !s.stopped && !s.timed_out && s.exit_code === 0;
  const meta = make("p", null, "runner-meta" + (ok || s.stopped ? "" : " failed"));
  meta.textContent = s.stopped ? "Stopped." : s.timed_out ? "Stopped: it ran for more than an hour." :
    (ok ? "Done" : "Failed with exit code " + s.exit_code) + (s.seconds ? " in " + s.seconds + " s" : "") + (term.label ? " · " + term.label : "");
  box.replaceChildren(meta);
  if (ok && term.after) {                   // packages a program needed: run it now
    notice("Installed. Running " + state.entry + "…");
    return term.after();
  }
  if (ok && term.then) {                    // the block's next line starts the program
    notice("Done. Running " + term.then + "…");
    return setTimeout(() => runnerState === state && openRunner(state.m, state.index, term.then), 600);
  }
  if (ok) {
    const entry = runnableEntry(state.files || []);
    if (entry && /\binstall\b|\badd\b|\bget\b/i.test(term.command) && current.messages.includes(state.m)) {
      const card = make("div", null, "runner-fix term-next");
      card.append(make("span", "Installed. " + entry.name + " can use it now."),
        button("▶ Run " + entry.name, () => openRunner(state.m, state.index, entry.name), "primary-action"));
      box.append(card);
    }
    return;
  }
  if (s.stopped) return;
  if (s.admin) {
    const card = make("div", null, "runner-fix");
    card.append(make("span", "This needs administrator rights. WESLA can open it in a new window as administrator; Windows asks you first."),
      button("Run as administrator", () => runAsAdmin(state), "primary-action"));
    box.append(card);
  }
  const fix = make("div", null, "runner-fix");
  fix.append(make("span", "It didn't work. WESLA can read the output and give you commands that work here."),
    button("Fix this", () => fixCommand(state), "primary-action"));
  box.append(fix);
}

async function runAsAdmin(state) {
  const term = state.term;
  try {
    const r = await (await api("terminal/admin", {command: term.lines.join("\n"), shell: term.shell, confirmed: Boolean(term.confirmed),
      files: (state.files || []).map(({name, content}) => ({name, content}))})).json();
    if (r.confirm) { notice("Run it here once and confirm it first."); return; }
    (term.after_box || $("runner-body")).append(make("p", r.message, r.ok ? "runner-hint" : "runner-error"));
  } catch (error) {
    notice(error.message);
  }
}

function fixCommand(state) {
  const term = state.term;
  if (!current.messages.includes(state.m)) { notice("Open the chat these commands came from, then try again."); return; }
  const output = term.chunks.filter(c => c[0] !== "in").map(c => c[1]).join("").trim().slice(-2000);
  const system = /Windows/i.test(navigator.userAgent) ? "Windows" : /Mac/i.test(navigator.userAgent) ? "macOS" : "Linux";
  const message = "I ran these commands in " + term.label + " on " + system + ":\n```" + term.shell + "\n" + term.lines.join("\n") +
    "\n```\nand got this:\n```\n" + (output || "(nothing; exit code " + term.done?.exit_code + ")") +
    "\n```\nWhat went wrong? Give me commands that work in " + term.label + " on " + system + ".";
  closeRunner();
  send(message);
}

function initRunner() {
  window.addEventListener("message", pageError);
  $("runner-close").onclick = closeRunner;
  $("runner-again").onclick = () => runnerState?.term ? startTerminal(runnerState, runnerState.term.confirmed) : runnerState?.files && runCode();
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
