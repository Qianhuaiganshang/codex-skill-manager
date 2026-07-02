from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse


PORT = int(os.environ.get("SKILL_MANAGER_PORT", "4876"))
CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
SKILLS_ROOT = CODEX_HOME / "skills"
SYSTEM_ROOT = SKILLS_ROOT / ".system"
INSTALLER_SCRIPT = (
    SYSTEM_ROOT
    / "skill-installer"
    / "scripts"
    / "install-skill-from-github.py"
)

CATEGORY_RULES = [
    ("AI News", ["ai hot", "news", "hotspot", "openai", "anthropic", "google"]),
    ("Publishing", ["wechat", "x", "twitter", "publisher", "publish", "post"]),
    ("Writing", ["write", "writing", "article", "draft", "edit", "markdown"]),
    ("Video Audio", ["video", "audio", "tts", "voice", "transcript", "subtitle"]),
    ("Image Visual", ["image", "illustrator", "visual", "icon", "sprite"]),
    ("PPT Slides", ["ppt", "pptx", "slide", "deck", "presentation"]),
    ("Ecommerce", ["ecommerce", "marketing", "product", "shopping"]),
    ("Development", ["implement", "prototype", "debug", "bug", "browser", "chrome", "git", "pre-commit", "coding", "code"]),
    ("Testing Review", ["test", "tdd", "review", "qa", "lint", "typecheck"]),
    ("Architecture", ["architecture", "design", "domain", "model", "interface", "refactor"]),
    ("Planning", ["plan", "prd", "issue", "triage", "handoff", "decision"]),
    ("Knowledge", ["obsidian", "vault", "knowledge", "glossary", "note"]),
    ("System Tools", ["installer", "creator", "setup", "storage", "automation", "skill", "plugin"]),
]

CATEGORY_LABELS = {
    "All": "全部",
    "System": "系统内置",
    "Other": "其他",
    "AI News": "AI 资讯",
    "Publishing": "内容发布",
    "Writing": "写作编辑",
    "Video Audio": "视频音频",
    "Image Visual": "图像视觉",
    "PPT Slides": "PPT 演示",
    "Ecommerce": "电商营销",
    "Development": "开发实现",
    "Testing Review": "测试评审",
    "Architecture": "架构设计",
    "Planning": "项目规划",
    "Knowledge": "知识管理",
    "System Tools": "系统工具",
}


def parse_frontmatter(markdown: str) -> dict[str, str]:
    if not markdown.startswith("---"):
        return {}
    match = re.match(r"^---\s*\n(.*?)\n---", markdown, re.S)
    if not match:
        return {}
    parsed: dict[str, str] = {}
    for line in match.group(1).splitlines():
        item = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not item:
            continue
        value = item.group(2).strip().strip("\"'")
        parsed[item.group(1)] = value
    return parsed


def classify_skill(name: str, description: str, is_system: bool) -> str:
    if is_system:
        return "System"
    haystack = f"{name} {description}".lower()
    for category, keywords in CATEGORY_RULES:
        if any(keyword.lower() in haystack for keyword in keywords):
            return category
    return "Other"


def list_skill_dirs(root: Path, is_system: bool) -> list[dict[str, object]]:
    if not root.exists():
        return []
    skills: list[dict[str, object]] = []
    for item in root.iterdir():
        if not item.is_dir() or (not is_system and item.name == ".system"):
            continue
        skill_md = item / "SKILL.md"
        metadata: dict[str, str] = {}
        description = ""
        has_skill_md = skill_md.exists()
        if has_skill_md:
            markdown = skill_md.read_text(encoding="utf-8-sig", errors="replace")
            metadata = parse_frontmatter(markdown)
            description = metadata.get("description", "")
        name = metadata.get("name", item.name)
        category = classify_skill(name, description, is_system)
        skills.append(
            {
                "id": item.name,
                "name": name,
                "description": description,
                "category": category,
                "categoryLabel": CATEGORY_LABELS.get(category, category),
                "path": str(item),
                "source": "system" if is_system else "user",
                "deletable": not is_system,
                "hasSkillMd": has_skill_md,
            }
        )
    return skills


def list_skills() -> dict[str, object]:
    skills = list_skill_dirs(SKILLS_ROOT, False) + list_skill_dirs(SYSTEM_ROOT, True)
    skills.sort(key=lambda item: (item["source"] == "system", str(item["name"]).lower()))
    counts: dict[str, int] = {}
    for skill in skills:
        category = str(skill["category"])
        counts[category] = counts.get(category, 0) + 1
    return {
        "skills": skills,
        "counts": counts,
        "root": str(SKILLS_ROOT),
        "labels": CATEGORY_LABELS,
    }


def assert_direct_user_skill(skill_id: str) -> Path:
    if not skill_id or skill_id == ".system":
        raise ValueError("Invalid skill id.")
    target = (SKILLS_ROOT / skill_id).resolve()
    root = SKILLS_ROOT.resolve()
    if target.parent != root:
        raise ValueError("Deletion is limited to direct children of the user skills directory.")
    if target == SYSTEM_ROOT.resolve():
        raise ValueError("System skills cannot be deleted here.")
    if not target.exists() or not target.is_dir():
        raise ValueError("Skill directory not found.")
    return target


def delete_skill(skill_id: str) -> None:
    target = assert_direct_user_skill(skill_id)
    shutil.rmtree(target)


def parse_install_input(raw_input: str) -> list[str]:
    raw = raw_input.strip()
    if not raw:
        raise ValueError("GitHub address is required.")
    if raw.lower().startswith("https://github.com/"):
        return ["--url", raw]
    colon_match = re.match(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+):(.+)$", raw)
    if colon_match:
        return ["--repo", colon_match.group(1), "--path", colon_match.group(2).lstrip("/")]
    parts = [part for part in raw.split("/") if part]
    if len(parts) >= 3 and re.match(r"^[A-Za-z0-9_.-]+$", parts[0]) and re.match(r"^[A-Za-z0-9_.-]+$", parts[1]):
        return ["--repo", f"{parts[0]}/{parts[1]}", "--path", "/".join(parts[2:])]
    raise ValueError("Use a GitHub /tree/... URL, owner/repo:path, or owner/repo/path.")


def install_skill(raw_input: str) -> dict[str, str]:
    if not INSTALLER_SCRIPT.exists():
        raise ValueError(f"Installer script not found: {INSTALLER_SCRIPT}")
    args = [sys.executable, str(INSTALLER_SCRIPT), *parse_install_input(raw_input)]
    result = subprocess.run(
        args,
        cwd=str(INSTALLER_SCRIPT.parent),
        env={**os.environ, "CODEX_HOME": str(CODEX_HOME)},
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError((result.stderr or result.stdout or f"Installer exited with code {result.returncode}").strip())
    return {"input": raw_input, "output": result.stdout.strip()}


def app_html() -> str:
    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Codex Skill Manager</title>
  <style>
    :root {
      --bg: #f7f8fa;
      --panel: #ffffff;
      --line: #d9dee7;
      --text: #151922;
      --muted: #697386;
      --accent: #0f766e;
      --accent-strong: #0b5d56;
      --danger: #b42318;
      --danger-bg: #fff1f0;
      --chip: #eef2f6;
      --shadow: 0 12px 34px rgba(18, 25, 38, 0.09);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font: 14px/1.45 "Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    button, input, select { font: inherit; }
    button {
      border: 1px solid var(--line);
      background: #fff;
      color: var(--text);
      height: 36px;
      border-radius: 7px;
      padding: 0 12px;
      cursor: pointer;
    }
    button:hover { border-color: #aab4c3; }
    button.primary { background: var(--accent); color: white; border-color: var(--accent); }
    button.primary:hover { background: var(--accent-strong); }
    button.danger { background: var(--danger-bg); color: var(--danger); border-color: #ffc9c4; }
    button:disabled { opacity: .52; cursor: not-allowed; }
    .app { min-height: 100vh; display: grid; grid-template-columns: 258px minmax(0, 1fr); }
    aside { background: #111827; color: #e5e7eb; padding: 20px 14px; border-right: 1px solid #0f172a; }
    .brand { display: flex; align-items: center; gap: 10px; padding: 0 8px 18px; border-bottom: 1px solid rgba(255,255,255,.1); margin-bottom: 16px; }
    .brand-mark { width: 32px; height: 32px; display: grid; place-items: center; border-radius: 8px; background: #0f766e; font-weight: 700; }
    .brand strong { display: block; font-size: 15px; }
    .brand span { color: #9ca3af; font-size: 12px; overflow-wrap: anywhere; }
    .side-label { color: #9ca3af; font-size: 12px; margin: 16px 8px 8px; }
    .category { width: 100%; display: flex; justify-content: space-between; align-items: center; color: #d1d5db; border: 0; background: transparent; text-align: left; padding: 8px; height: 34px; }
    .category.active { color: white; background: rgba(255,255,255,.09); }
    .category .count { color: #9ca3af; font-size: 12px; }
    main { padding: 24px; min-width: 0; }
    .toolbar { display: grid; grid-template-columns: minmax(220px, 1fr) 170px auto; gap: 10px; align-items: center; margin-bottom: 16px; }
    .search, .select, .install input { width: 100%; height: 38px; border: 1px solid var(--line); border-radius: 7px; padding: 0 12px; background: #fff; color: var(--text); }
    .install { display: grid; grid-template-columns: minmax(280px, 1fr) auto; gap: 10px; align-items: center; background: var(--panel); border: 1px solid var(--line); padding: 14px; border-radius: 8px; margin-bottom: 16px; box-shadow: var(--shadow); }
    .install small { grid-column: 1 / -1; color: var(--muted); }
    .stats { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 16px; }
    .stat { min-width: 112px; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; }
    .stat strong { display: block; font-size: 19px; }
    .stat span { color: var(--muted); font-size: 12px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(310px, 1fr)); gap: 12px; }
    .card { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 14px; min-height: 178px; display: flex; flex-direction: column; gap: 10px; box-shadow: 0 1px 3px rgba(18, 25, 38, 0.04); }
    .card-head { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; }
    .title { min-width: 0; }
    .title h2 { margin: 0; font-size: 16px; line-height: 1.25; overflow-wrap: anywhere; }
    .title .id { color: var(--muted); font-size: 12px; margin-top: 2px; overflow-wrap: anywhere; }
    .badge { white-space: nowrap; background: var(--chip); color: #344054; font-size: 12px; border-radius: 999px; padding: 3px 8px; }
    .desc { color: #364152; margin: 0; min-height: 42px; overflow-wrap: anywhere; }
    .meta { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; margin-top: auto; }
    .actions { display: flex; justify-content: flex-end; gap: 8px; }
    .toast { position: fixed; right: 18px; bottom: 18px; max-width: min(520px, calc(100vw - 36px)); background: #111827; color: #fff; padding: 12px 14px; border-radius: 8px; box-shadow: var(--shadow); display: none; white-space: pre-wrap; }
    .empty { padding: 28px; border: 1px dashed var(--line); border-radius: 8px; color: var(--muted); background: rgba(255,255,255,.62); }
    @media (max-width: 760px) {
      .app { grid-template-columns: 1fr; }
      .toolbar { grid-template-columns: 1fr; }
      .install { grid-template-columns: 1fr; }
      main { padding: 16px; }
    }
  </style>
</head>
<body>
  <div class="app">
    <aside>
      <div class="brand">
        <div class="brand-mark">S</div>
        <div><strong>Skill Manager</strong><span id="rootLabel"></span></div>
      </div>
      <button class="category active" data-category="All"><span>全部</span><span class="count" id="allCount">0</span></button>
      <div class="side-label">分类</div>
      <div id="categories"></div>
    </aside>
    <main>
      <section class="install">
        <input id="installInput" placeholder="GitHub 地址，例如 https://github.com/openai/skills/tree/main/skills/.curated/name 或 owner/repo:path" />
        <button class="primary" id="installBtn">安装</button>
        <small>安装会调用 Codex 内置 skill-installer。安装后如要让 Codex 会话识别新 skill，通常需要重启 Codex。</small>
      </section>
      <div class="toolbar">
        <input class="search" id="searchInput" placeholder="按名称、描述、路径筛选" />
        <select class="select" id="sourceFilter">
          <option value="all">全部来源</option>
          <option value="user">用户安装</option>
          <option value="system">系统内置</option>
        </select>
        <button id="refreshBtn">刷新</button>
      </div>
      <div class="stats">
        <div class="stat"><strong id="totalStat">0</strong><span>全部 skills</span></div>
        <div class="stat"><strong id="userStat">0</strong><span>用户安装</span></div>
        <div class="stat"><strong id="systemStat">0</strong><span>系统内置</span></div>
      </div>
      <section id="grid" class="grid"></section>
    </main>
  </div>
  <div id="toast" class="toast"></div>
  <script>
    const state = { skills: [], labels: {}, category: "All", query: "", source: "all" };
    const grid = document.getElementById("grid");
    const categories = document.getElementById("categories");
    const toast = document.getElementById("toast");

    function showToast(message) {
      toast.textContent = message;
      toast.style.display = "block";
      clearTimeout(window.toastTimer);
      window.toastTimer = setTimeout(() => toast.style.display = "none", 5200);
    }
    async function api(path, options) {
      const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Request failed");
      return payload;
    }
    function escapeHtml(value) {
      return String(value || "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
    }
    function label(category) { return state.labels[category] || category; }
    function filteredSkills() {
      const query = state.query.trim().toLowerCase();
      return state.skills.filter((skill) => {
        const inCategory = state.category === "All" || skill.category === state.category;
        const inSource = state.source === "all" || skill.source === state.source;
        const inQuery = !query || [skill.name, skill.id, skill.description, skill.path, skill.categoryLabel].join(" ").toLowerCase().includes(query);
        return inCategory && inSource && inQuery;
      });
    }
    function renderCategories() {
      const counts = new Map();
      for (const skill of state.skills) counts.set(skill.category, (counts.get(skill.category) || 0) + 1);
      const entries = [...counts.entries()].sort((a, b) => label(a[0]).localeCompare(label(b[0]), "zh-Hans-CN"));
      document.getElementById("allCount").textContent = state.skills.length;
      categories.innerHTML = entries.map(([category, count]) => '<button class="category ' + (state.category === category ? "active" : "") + '" data-category="' + escapeHtml(category) + '"><span>' + escapeHtml(label(category)) + '</span><span class="count">' + count + '</span></button>').join("");
      document.querySelectorAll(".category").forEach((button) => {
        button.classList.toggle("active", button.dataset.category === state.category);
        button.onclick = () => { state.category = button.dataset.category; render(); };
      });
    }
    function renderGrid() {
      const skills = filteredSkills();
      if (!skills.length) {
        grid.className = "";
        grid.innerHTML = '<div class="empty">没有匹配的 skill。</div>';
        return;
      }
      grid.className = "grid";
      grid.innerHTML = skills.map((skill) => '<article class="card"><div class="card-head"><div class="title"><h2>' + escapeHtml(skill.name) + '</h2><div class="id">' + escapeHtml(skill.id) + '</div></div><span class="badge">' + escapeHtml(skill.categoryLabel) + '</span></div><p class="desc">' + escapeHtml(skill.description || "未提供 description。") + '</p><div class="meta">' + escapeHtml(skill.source === "system" ? "系统内置" : "用户安装") + ' · ' + escapeHtml(skill.path) + '</div><div class="actions"><button data-copy="' + escapeHtml(skill.path) + '">复制路径</button><button class="danger" data-delete="' + escapeHtml(skill.id) + '" ' + (skill.deletable ? "" : "disabled") + '>永久删除</button></div></article>').join("");
      grid.querySelectorAll("[data-copy]").forEach((button) => {
        button.onclick = async () => { await navigator.clipboard.writeText(button.dataset.copy); showToast("已复制路径"); };
      });
      grid.querySelectorAll("[data-delete]").forEach((button) => {
        button.onclick = async () => {
          const id = button.dataset.delete;
          const typed = prompt('永久删除 skill "' + id + '"？请输入 DELETE 确认。');
          if (typed !== "DELETE") return;
          await api("/api/skills/" + encodeURIComponent(id), { method: "DELETE" });
          showToast("已永久删除 " + id);
          await load();
        };
      });
    }
    function renderStats() {
      document.getElementById("totalStat").textContent = state.skills.length;
      document.getElementById("userStat").textContent = state.skills.filter((skill) => skill.source === "user").length;
      document.getElementById("systemStat").textContent = state.skills.filter((skill) => skill.source === "system").length;
    }
    function render() { renderCategories(); renderStats(); renderGrid(); }
    async function load() {
      try {
        const payload = await api("/api/skills");
        state.skills = payload.skills;
        state.labels = payload.labels;
        document.getElementById("rootLabel").textContent = payload.root;
        render();
      } catch (error) { showToast(error.message); }
    }
    document.getElementById("searchInput").oninput = (event) => { state.query = event.target.value; renderGrid(); };
    document.getElementById("sourceFilter").onchange = (event) => { state.source = event.target.value; renderGrid(); };
    document.getElementById("refreshBtn").onclick = load;
    document.getElementById("installBtn").onclick = async () => {
      const input = document.getElementById("installInput");
      const value = input.value.trim();
      if (!value) return showToast("请输入 GitHub skill 地址。");
      const button = document.getElementById("installBtn");
      button.disabled = true;
      button.textContent = "安装中";
      try {
        const payload = await api("/api/install", { method: "POST", body: JSON.stringify({ input: value }) });
        showToast(payload.output || "安装完成。重启 Codex 后可识别新 skill。");
        input.value = "";
        await load();
      } catch (error) { showToast(error.message); }
      finally { button.disabled = false; button.textContent = "安装"; }
    };
    load();
  </script>
</body>
</html>"""


class SkillManagerHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        sys.stdout.write("%s - %s\n" % (self.address_string(), format % args))

    def send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 1024 * 1024:
            raise ValueError("Request body too large.")
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/":
                body = app_html().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path == "/api/skills":
                self.send_json(200, list_skills())
                return
            self.send_json(404, {"error": "Not found"})
        except Exception as exc:
            self.send_json(400, {"error": str(exc)})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        try:
            prefix = "/api/skills/"
            if parsed.path.startswith(prefix):
                skill_id = unquote(parsed.path[len(prefix):])
                delete_skill(skill_id)
                self.send_json(200, {"ok": True})
                return
            self.send_json(404, {"error": "Not found"})
        except Exception as exc:
            self.send_json(400, {"error": str(exc)})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/install":
                body = self.read_json()
                result = install_skill(str(body.get("input", "")))
                self.send_json(200, {"ok": True, **result})
                return
            self.send_json(404, {"error": "Not found"})
        except Exception as exc:
            self.send_json(400, {"error": str(exc)})


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", PORT), SkillManagerHandler)
    print(f"Skill Manager running at http://127.0.0.1:{PORT}")
    print(f"Managing {SKILLS_ROOT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
