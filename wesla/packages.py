"""Which packages a program needs, and fetching them, for the languages whose package tools need help:
Java (jars from Maven Central), Rust (crates, built with Cargo), C# (NuGet) and R (CRAN).

Python, JavaScript, Go and Ruby are handled in runner.py with pip/uv, npm, go get and gem.
Everything goes into WESLA's own code folder (data/runner), never into the system.
"""
from __future__ import annotations

import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .log import get_logger

log = get_logger(__name__)
MAVEN = "https://repo1.maven.org/maven2"
USER_AGENT = "wesla-code-runner"


def _get(url: str, timeout: float = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


# ---------- Java ----------
JAVA_BUILTIN = ("java.", "javax.", "jdk.", "sun.", "com.sun.", "org.w3c.", "org.xml.", "org.ietf.", "org.omg.", "netscape.")
# package prefix -> Maven "group:artifact", for the libraries programs use most
JAVA_LIBRARIES = {
    "com.google.gson": "com.google.code.gson:gson", "org.json": "org.json:json",
    "org.apache.commons.lang3": "org.apache.commons:commons-lang3", "org.apache.commons.io": "commons-io:commons-io",
    "org.apache.commons.csv": "org.apache.commons:commons-csv", "org.apache.commons.math3": "org.apache.commons:commons-math3",
    "org.apache.commons.text": "org.apache.commons:commons-text", "org.apache.commons.collections4": "org.apache.commons:commons-collections4",
    "com.fasterxml.jackson.databind": "com.fasterxml.jackson.core:jackson-databind",
    "com.fasterxml.jackson.core": "com.fasterxml.jackson.core:jackson-core",
    "com.fasterxml.jackson.annotation": "com.fasterxml.jackson.core:jackson-annotations",
    "org.jsoup": "org.jsoup:jsoup", "com.google.common": "com.google.guava:guava", "okhttp3": "com.squareup.okhttp3:okhttp",
    "org.junit": "junit:junit", "org.hamcrest": "org.hamcrest:hamcrest", "org.slf4j": "org.slf4j:slf4j-simple",
    "org.apache.poi": "org.apache.poi:poi-ooxml", "com.opencsv": "com.opencsv:opencsv", "lombok": "org.projectlombok:lombok",
    "org.jfree": "org.jfree:jfreechart", "com.itextpdf": "com.itextpdf:itextpdf", "org.apache.pdfbox": "org.apache.pdfbox:pdfbox",
    "org.yaml.snakeyaml": "org.yaml:snakeyaml", "org.sqlite": "org.xerial:sqlite-jdbc", "com.mysql": "com.mysql:mysql-connector-j",
    "org.postgresql": "org.postgresql:postgresql", "org.h2": "com.h2database:h2", "redis.clients.jedis": "redis.clients:jedis",
    "com.mongodb": "org.mongodb:mongodb-driver-sync", "org.mongodb": "org.mongodb:mongodb-driver-sync",
    "io.javalin": "io.javalin:javalin", "spark": "com.sparkjava:spark-core", "org.joda.time": "joda-time:joda-time",
    "com.google.zxing": "com.google.zxing:javase", "org.apache.httpcomponents": "org.apache.httpcomponents.client5:httpclient5",
    "org.apache.hc.client5": "org.apache.httpcomponents.client5:httpclient5", "org.mindrot.jbcrypt": "org.mindrot:jbcrypt",
    "io.jsonwebtoken": "io.jsonwebtoken:jjwt", "org.bouncycastle": "org.bouncycastle:bcprov-jdk18on",
}
# JDBC drivers are loaded by URL, with no import to see
JDBC = {"jdbc:sqlite": ("org.sqlite", "org/sqlite/JDBC.class"), "jdbc:mysql": ("com.mysql", "com/mysql/cj/jdbc/Driver.class"),
        "jdbc:postgresql": ("org.postgresql", "org/postgresql/Driver.class"), "jdbc:h2": ("org.h2", "org/h2/Driver.class")}
MAX_JARS = 40


def java_imports(sources: dict[str, str]) -> dict[str, str]:
    """{import -> what to look for in the jars}: a class file, or a folder for a .* import."""
    code = "\n".join(c for n, c in sources.items() if n.endswith(".java"))
    local = set(re.findall(r"^\s*package\s+([\w.]+)\s*;", code, re.M))
    found = {}
    for static, name, star in re.findall(r"^\s*import\s+(static\s+)?([\w.]+?)(\.\*)?\s*;", code, re.M):
        if static and not star:
            name = name.rsplit(".", 1)[0]                     # import static a.b.C.method -> class a.b.C
        if name.startswith(JAVA_BUILTIN) or any(name == p or name.startswith(p + ".") for p in local):
            continue
        if star and not static:
            found[name] = name.replace(".", "/") + "/"
        else:
            found[name] = name.replace(".", "/") + ".class"
    for url, (package, cls) in JDBC.items():
        if url in code:
            found[package] = cls
    return found


def _jar_index(libs: Path) -> set[str]:
    names: set[str] = set()
    for jar in libs.glob("*.jar") if libs.exists() else []:
        try:
            with zipfile.ZipFile(jar) as z:
                names.update(z.namelist())
        except (OSError, zipfile.BadZipFile):
            continue
    return names


def java_missing(sources: dict[str, str], libs: Path) -> list[str]:
    wanted = java_imports(sources)
    if not wanted:
        return []
    have = _jar_index(libs)
    missing = set()
    for name, entry in wanted.items():
        ok = any(n.startswith(entry) for n in have) if entry.endswith("/") else entry in have
        if not ok:
            missing.add(_library_key(name))
    return sorted(missing)


def _library_key(name: str) -> str:
    """The import as a library name: the longest known package prefix, or the class's package."""
    best = max((p for p in JAVA_LIBRARIES if name == p or name.startswith(p + ".")), key=len, default="")
    if best:
        return best
    parts = name.split(".")
    return ".".join(parts[:-1]) if parts[-1][:1].isupper() and len(parts) > 2 else name


def _latest(group: str, artifact: str) -> str:
    meta = ET.fromstring(_get(f"{MAVEN}/{group.replace('.', '/')}/{artifact}/maven-metadata.xml"))
    versions = [v.text for v in meta.iter("version") if v.text]
    stable = [v for v in versions if not re.search(r"alpha|beta|rc|-m\d|snapshot|android|preview", v, re.I)]
    return (meta.findtext("versioning/release") if not stable else stable[-1]) or versions[-1]


def _search(name: str) -> str | None:
    """Maven Central's class search, for a library not in the table: a result whose group matches the import."""
    query = urllib.parse.quote(f'fc:"{name}"' if name[-1:].isupper() or "." in name else name)
    try:
        import json
        data = json.loads(_get(f"https://search.maven.org/solrsearch/select?q={query}&rows=20&wt=json", timeout=30))
    except Exception as exc:
        log.info("maven search failed for %s: %s", name, exc)
        return None
    head = ".".join(name.split(".")[:2])
    for doc in data.get("response", {}).get("docs", []):
        if doc["g"].startswith(head) or head.startswith(doc["g"]):
            return f"{doc['g']}:{doc['a']}"
    return None


def _pom_dependencies(group: str, artifact: str, version: str) -> list[tuple[str, str, str]]:
    try:
        pom = ET.fromstring(_get(f"{MAVEN}/{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}.pom"))
    except Exception:
        return []
    ns = {"m": pom.tag.split("}")[0].strip("{")} if pom.tag.startswith("{") else {}
    q = (lambda tag: f"m:{tag}") if ns else (lambda tag: tag)
    props = {"project.version": version, "version": version}
    for prop in pom.findall(q("properties") + "/*", ns):
        props[prop.tag.split("}")[-1]] = (prop.text or "").strip()
    out = []
    for dep in pom.findall(f"{q('dependencies')}/{q('dependency')}", ns):
        text = lambda tag: (dep.findtext(q(tag), default="", namespaces=ns) or "").strip()
        if text("scope") in {"test", "provided", "system", "import"} or text("optional") == "true" or text("type") == "pom":
            continue
        g, a, v = text("groupId"), text("artifactId"), text("version")
        g = props.get(g[2:-1], g) if g.startswith("${") else g
        v = re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m[1], m[0]), v)
        if v.startswith("[") or "${" in v:
            v = ""
        out.append((g, a, v))
    return out


def java_install(names: list[str], libs: Path) -> dict:
    """Download the jars for these imports, with the jars they need, into libs."""
    libs.mkdir(parents=True, exist_ok=True)
    lines, failed = [], []
    queue: list[tuple[str, str, str, int]] = []
    for name in names:
        coordinate = JAVA_LIBRARIES.get(name) or _search(name)
        if not coordinate:
            failed.append(name)
            lines.append(f"No library on Maven Central matches {name}.")
            continue
        g, a = coordinate.split(":")
        queue.append((g, a, "", 0))
    seen: set[str] = {p.name.rsplit("-", 1)[0] for p in libs.glob("*.jar")}
    fetched = 0
    while queue and fetched < MAX_JARS:
        g, a, v, depth = queue.pop(0)
        if a in seen:
            continue
        seen.add(a)
        try:
            v = v or _latest(g, a)
            data = _get(f"{MAVEN}/{g.replace('.', '/')}/{a}/{v}/{a}-{v}.jar", timeout=180)
        except Exception as exc:
            lines.append(f"Couldn't download {g}:{a}:{v}: {exc}")
            if depth == 0:
                failed.append(a)
            continue
        (libs / f"{a}-{v}.jar").write_bytes(data)
        fetched += 1
        lines.append(f"Downloaded {g}:{a}:{v} ({len(data) // 1024} KB)")
        if depth < 3:
            queue += [(dg, da, dv, depth + 1) for dg, da, dv in _pom_dependencies(g, a, v)]
    ok = not failed
    return dict(ok=ok, exit_code=0 if ok else 1, stdout="\n".join(lines), stderr="" if ok else "Not found: " + ", ".join(failed),
                timed_out=False, seconds=0)


# ---------- Rust ----------
RUST_STD = {"std", "core", "alloc", "crate", "self", "super", "proc_macro", "test"}
# crates programs often use by full path (rand::thread_rng()) without a `use` line
RUST_KNOWN = {"rand", "regex", "chrono", "serde_json", "reqwest", "tokio", "clap", "itertools", "lazy_static", "once_cell",
              "anyhow", "thiserror", "num", "colored", "crossterm", "rayon", "csv", "uuid", "sha2", "base64", "image"}
RUST_FEATURES = {"serde": '{ version = "*", features = ["derive"] }', "tokio": '{ version = "*", features = ["full"] }',
                 "reqwest": '{ version = "*", features = ["blocking", "json"] }', "uuid": '{ version = "*", features = ["v4"] }',
                 "chrono": '{ version = "*", features = ["serde"] }', "clap": '{ version = "*", features = ["derive"] }'}


def rust_crates(sources: dict[str, str]) -> list[str]:
    code = "\n".join(c for n, c in sources.items() if n.endswith(".rs"))
    local = {Path(n).stem for n in sources if n.endswith(".rs")} | set(re.findall(r"^\s*(?:pub\s+)?mod\s+(\w+)", code, re.M))
    found = set(re.findall(r"^\s*(?:pub\s+)?use\s+(?:::)?([a-z_][a-z0-9_]*)", code, re.M))
    found |= set(re.findall(r"^\s*extern\s+crate\s+([a-z_][a-z0-9_]*)", code, re.M))
    found |= {c for c in RUST_KNOWN if re.search(rf"(?<![\w:]){c}::", code)}
    if re.search(r"#\[derive\([^)]*\b(?:Serialize|Deserialize)\b", code):
        found.add("serde")
    return sorted(found - RUST_STD - local)


def rust_missing(crates: list[str], cargo_home: Path) -> list[str]:
    cache = cargo_home / "registry" / "cache"
    have = {p.name.rsplit("-", 1)[0].replace("-", "_") for p in cache.glob("*/*.crate")} if cache.exists() else set()
    return [c for c in crates if c.replace("-", "_") not in have]


def cargo_toml(crates: list[str]) -> str:
    deps = "\n".join(f"{c} = {RUST_FEATURES.get(c, chr(34) + '*' + chr(34))}" for c in crates)
    return ('[package]\nname = "program"\nversion = "0.1.0"\nedition = "2021"\n\n[dependencies]\n' + deps +
            '\n\n[profile.release]\nopt-level = 1\ndebug = false\n')


# ---------- C# ----------
NUGET_KNOWN = {
    "Newtonsoft.Json": "Newtonsoft.Json", "Microsoft.Data.Sqlite": "Microsoft.Data.Sqlite",
    "Microsoft.EntityFrameworkCore": "Microsoft.EntityFrameworkCore", "Microsoft.Extensions.Hosting": "Microsoft.Extensions.Hosting",
    "Microsoft.Extensions.DependencyInjection": "Microsoft.Extensions.DependencyInjection",
    "Microsoft.Extensions.Configuration": "Microsoft.Extensions.Configuration", "MathNet.Numerics": "MathNet.Numerics",
    "Spectre.Console": "Spectre.Console", "HtmlAgilityPack": "HtmlAgilityPack", "CsvHelper": "CsvHelper", "Dapper": "Dapper",
    "RestSharp": "RestSharp", "Serilog": "Serilog", "Humanizer": "Humanizer", "AutoMapper": "AutoMapper", "Polly": "Polly",
    "Bogus": "Bogus", "MongoDB.Driver": "MongoDB.Driver", "MongoDB.Bson": "MongoDB.Driver", "Npgsql": "Npgsql",
    "MySql.Data": "MySql.Data", "StackExchange.Redis": "StackExchange.Redis", "YamlDotNet": "YamlDotNet",
    "SixLabors.ImageSharp": "SixLabors.ImageSharp", "ClosedXML": "ClosedXML", "NAudio": "NAudio", "FluentValidation": "FluentValidation",
    "MediatR": "MediatR", "NUnit.Framework": "NUnit", "Xunit": "xunit", "OpenAI": "OpenAI", "Azure": "Azure.Core",
}


def nuget_packages(sources: dict[str, str]) -> list[str]:
    code = "\n".join(c for n, c in sources.items() if n.endswith(".cs"))
    declared = set(re.findall(r"^\s*namespace\s+([\w.]+)", code, re.M))
    out = set()
    for ns in re.findall(r"^\s*(?:global\s+)?using\s+(?:static\s+)?([A-Z][\w.]*)\s*;", code, re.M):
        if any(ns == d or ns.startswith(d + ".") for d in declared):
            continue
        known = max((k for k in NUGET_KNOWN if ns == k or ns.startswith(k + ".")), key=len, default="")
        if known:
            out.add(NUGET_KNOWN[known])
        elif ns.split(".")[0] not in {"System", "Microsoft", "Windows"}:
            out.add(".".join(ns.split(".")[:2]))
    return sorted(out)


def _version_key(v: str):
    return [int(p) if p.isdigit() else -1 for p in re.split(r"[.-]", v)]


def nuget_version(cache: Path, package: str) -> str | None:
    folder = cache / package.lower()
    versions = [p.name for p in folder.iterdir() if p.is_dir()] if folder.exists() else []
    stable = [v for v in versions if "-" not in v] or versions
    return max(stable, key=_version_key) if stable else None


# ---------- R ----------
R_BASE = set("base stats utils graphics grDevices methods datasets tools parallel grid splines stats4 tcltk compiler "
             "MASS lattice Matrix nlme survival boot cluster codetools foreign KernSmooth rpart class nnet spatial mgcv".split())


def r_packages(sources: dict[str, str]) -> list[str]:
    code = "\n".join(c for n, c in sources.items() if n.lower().endswith(".r"))
    code = re.sub(r"#.*", "", code)
    found = set(re.findall(r"\b(?:library|require|requireNamespace)\(\s*['\"]?([A-Za-z][\w.]*)", code))
    found |= set(re.findall(r"\b([A-Za-z][\w.]*):::?[A-Za-z_.]", code))
    return sorted(found - R_BASE)


def r_missing(packages: list[str], libraries: list[Path]) -> list[str]:
    return [p for p in packages if not any((lib / p / "DESCRIPTION").exists() for lib in libraries)]
