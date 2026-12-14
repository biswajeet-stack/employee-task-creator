"""Backend server for the AI Employee Task Creator & Progress Tracker."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
DATA_FILE = BASE_DIR / "data" / "todos.json"
GEMINI_MODEL = "gemini-2.5-flash"

# Fallback resource catalog if Gemini is unavailable
RESOURCE_CATALOG: list[tuple[tuple[str, ...], str, list[dict[str, str]]]] = [
    (
        ("phantombuster", "outbound", "connection", "lead", "crm", "zoho", "email", "newsletter"),
        "CRM & Outbound",
        [
            {
                "title": "CRM & Outbound Data Hygiene Checklist",
                "url": "checklist://crm-outbound",
                "kind": "checklist",
                "description": "1) Export/sync accepted connections 2) Deduplicate contact fields 3) Tag campaign source 4) Verify workspace.",
            },
        ],
    ),
    (
        ("content", "pillar", "brand", "social", "post", "copy", "creative"),
        "Content Strategy",
        [
            {
                "title": "Brand Content Pillars Template",
                "url": "template://content-pillars",
                "kind": "template",
                "description": "Define 3-4 core themes, target audience pain points, content formats, and cadence.",
            },
        ],
    ),
    (
        ("campaign", "ideate", "plan", "strategy", "discuss", "launch"),
        "Campaign Planning",
        [
            {
                "title": "Campaign Ideation Brief",
                "url": "template://campaign-brief",
                "kind": "template",
                "description": "Outline objective, audience segment, core hook, channel mix, and success metric per option.",
            },
        ],
    ),
    (
        ("report", "summary", "compile", "document", "brief", "analysis", "spreadsheet", "excel", "csv", "data"),
        "Reporting & Analysis",
        [
            {
                "title": "Executive Status Report Checklist",
                "url": "checklist://report",
                "kind": "checklist",
                "description": "1) Verify data source & timestamps 2) Highlight anomalies 3) Add key takeaways 4) Review before sharing.",
            },
        ],
    ),
    (
        ("api", "code", "deploy", "test", "bug", "fix", "build", "integrate", "script", "database"),
        "Engineering",
        [
            {
                "title": "Implementation & Testing Checklist",
                "url": "checklist://api",
                "kind": "checklist",
                "description": "1) Validate inputs & auth 2) Handle errors & timeouts 3) Log outputs 4) Test edge cases.",
            },
        ],
    ),
]

DEFAULT_RESOURCE = {
    "title": "Task Execution & Focus Guide",
    "url": "checklist://general",
    "kind": "checklist",
    "description": "Break the task into a 15-minute first step, define 'done', and update progress once complete.",
}


def load_env(env_path: Path) -> dict[str, str]:
    """Load key=value pairs from .env without overriding existing environment vars."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        values[key] = val
        os.environ.setdefault(key, val)
    return values


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ordinal_date_label(dt: datetime | None = None) -> str:
    """Format date like '12th December 2026'."""
    now = dt or datetime.now()
    day = now.day
    if 11 <= day <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix} {now.strftime('%B %Y')}"


def read_store() -> dict:
    if not DATA_FILE.exists():
        return {"plans": []}
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"plans": []}


def write_store(store: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(store, indent=2), encoding="utf-8")


def fallback_parse_statement(statement: str) -> list[dict]:
    """Deterministic fallback parser when Gemini is unavailable."""
    cleaned = re.sub(r"\s+", " ", statement).strip()
    raw_parts = re.split(
        r"(?:\r?\n|;|(?:\s*,?\s+(?:and\s+then|then)\s+)|,\s+(?=[a-z])|(?:\s*\d+\.\s+))",
        cleaned,
        flags=re.IGNORECASE,
    )
    results: list[dict] = []
    for part in raw_parts:
        item = part.strip(" ,.-•*")
        item = re.sub(
            r"^(?:i\s+will|i'll|i\s+need\s+to|i\s+am\s+going\s+to|we\s+will|we\s+need\s+to|also|to)\s+",
            "",
            item,
            flags=re.IGNORECASE,
        ).strip()
        if len(item) < 3:
            continue
        sentence = item[0].upper() + item[1:]
        lower = sentence.lower()
        category = "General Task"
        resources: list[dict[str, str]] = []
        for keywords, cat_name, cat_res in RESOURCE_CATALOG:
            if any(re.search(rf"\b{re.escape(kw)}", lower) for kw in keywords):
                category = cat_name
                resources.extend({**r, "id": str(uuid.uuid4())} for r in cat_res)
                break
        if not resources:
            resources.append({**DEFAULT_RESOURCE, "id": str(uuid.uuid4())})
        results.append({"category": category, "title": sentence, "resources": resources})

    if not results:
        results.append(
            {
                "category": "General Task",
                "title": cleaned[0].upper() + cleaned[1:],
                "resources": [{**DEFAULT_RESOURCE, "id": str(uuid.uuid4())}],
            }
        )
    return results


def generate_tasks_with_gemini(statement: str, employee_name: str, department: str) -> tuple[list[dict], str]:
    """Use Gemini to turn rough employee notes into structured, properly written tasks + resources."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return fallback_parse_statement(statement), "fallback"

    prompt = f"""You are an executive assistant helping an employee turn rough work notes into a crisp, professional Daily To-Do list with helpful task resources.

Employee: {employee_name}
Department: {department}
Raw statement:
\"\"\"{statement}\"\"\"

Instructions:
1. Split the raw statement into distinct, actionable tasks.
2. For each task, assign a short, clear "category" (2 to 4 words, Title Case, e.g., "Automation & Outbound", "Content Strategy", "Campaign Planning", "CRM & Email Campaigns").
3. Rewrite each task's "title" as one clean, grammatically proper, natural-sounding imperative sentence. Preserve all specific names, tools, brands, counts, deadlines, and parenthetical context from the user's statement (e.g., "by the end of the day", "(working in PJ Sir's account/workspace)"). Do NOT invent fake details.
4. For each task, provide 1 to 2 practical, genuinely helpful "resources" (checklists, templates, tool guides, or official documentation URLs when well-known and accurate; otherwise use "checklist://task-guide" or "template://task-brief" with concrete, step-by-step advice in "description").

Return ONLY valid JSON matching this schema:
{{
  "tasks": [
    {{
      "category": "string",
      "title": "string",
      "resources": [
        {{
          "title": "string",
          "url": "string",
          "kind": "checklist | template | guide | reference | tool",
          "description": "string"
        }}
      ]
    }}
  ]
}}"""

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={urllib.parse.quote(api_key)}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
            text = raw["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            ai_tasks = parsed.get("tasks") or []
            if not ai_tasks:
                return fallback_parse_statement(statement), "fallback"

            normalized: list[dict] = []
            for item in ai_tasks:
                cat = str(item.get("category", "")).strip() or "General Task"
                title = str(item.get("title", "")).strip()
                if not title:
                    continue
                res_list = []
                for r in item.get("resources") or []:
                    r_title = str(r.get("title", "")).strip()
                    if not r_title:
                        continue
                    res_list.append(
                        {
                            "id": str(uuid.uuid4()),
                            "title": r_title,
                            "url": str(r.get("url", "")).strip() or "checklist://guide",
                            "kind": str(r.get("kind", "")).strip() or "guide",
                            "description": str(r.get("description", "")).strip(),
                        }
                    )
                if not res_list:
                    res_list.append({**DEFAULT_RESOURCE, "id": str(uuid.uuid4())})
                normalized.append({"category": cat, "title": title, "resources": res_list})

            if not normalized:
                return fallback_parse_statement(statement), "fallback"
            return normalized, "gemini"
    except Exception as exc:
        print(f"Gemini fallback triggered: {exc}")
        return fallback_parse_statement(statement), "fallback"


def build_formatted_messages(plan: dict) -> dict[str, str]:
    """Build shareable Daily To-Do and Progress Update messages matching the user's format."""
    date_str = plan.get("dateLabel") or ordinal_date_label()
    tasks = plan.get("tasks", [])

    plain_lines = [f"Daily To-Do | {date_str}", ""]
    md_lines = [f"**Daily To-Do | {date_str}**", ""]
    update_lines = [f"Progress Update | {date_str} ({plan.get('employeeName', 'Employee')})", ""]

    for t in tasks:
        cat = t.get("category") or "Task"
        title = t.get("title", "")
        plain_lines.append(f"• {cat}: {title}")
        md_lines.append(f"• **{cat}:** {title}")

        status = t.get("status", "pending")
        pct = t.get("progress", 0)
        if status == "completed":
            tag = "[Done]"
        elif status == "in_progress":
            tag = f"[In Progress - {pct}%]"
        else:
            tag = "[Pending]"
        update_lines.append(f"• {tag} {cat}: {title}")

    return {
        "dailyPlain": "\n".join(plain_lines),
        "dailyMarkdown": "\n".join(md_lines),
        "progressPlain": "\n".join(update_lines),
    }


def compute_plan_stats(plan: dict) -> dict:
    tasks = plan.get("tasks", [])
    total = len(tasks)
    if total == 0:
        return {"total": 0, "completed": 0, "in_progress": 0, "pending": 0, "percent": 0}
    completed = sum(1 for t in tasks if t["status"] == "completed")
    in_progress = sum(1 for t in tasks if t["status"] == "in_progress")
    pending = total - completed - in_progress
    percent = round(sum(t.get("progress", 0) for t in tasks) / total)
    return {
        "total": total,
        "completed": completed,
        "in_progress": in_progress,
        "pending": pending,
        "percent": percent,
    }


def enrich_plan(plan: dict) -> dict:
    return {
        **plan,
        "stats": compute_plan_stats(plan),
        "messages": build_formatted_messages(plan),
    }


class AppHandler(BaseHTTPRequestHandler):
    """HTTP request handler for static assets and REST API routes."""

    def log_message(self, format: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {format % args}")

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw) if raw.strip() else {}

    def serve_static(self, rel_path: str) -> None:
        safe_rel = rel_path.lstrip("/") or "index.html"
        target = (PUBLIC_DIR / safe_rel).resolve()
        if not str(target).startswith(str(PUBLIC_DIR.resolve())) or not target.is_file():
            self.send_json(404, {"error": "Not found"})
            return
        mime, _ = mimetypes.guess_type(str(target))
        content = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json(
                200,
                {"ok": True, "aiEnabled": bool(os.environ.get("GEMINI_API_KEY", "").strip())},
            )
            return

        if parsed.path == "/api/plans":
            store = read_store()
            plans = [enrich_plan(p) for p in store.get("plans", [])]
            self.send_json(200, {"plans": plans})
            return

        self.serve_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        try:
            body = self.read_json_body()
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Invalid JSON body"})
            return

        if parsed.path == "/api/plans":
            employee_name = str(body.get("employeeName", "")).strip() or "Employee"
            department = str(body.get("department", "")).strip() or "General"
            statement = str(body.get("statement", "")).strip()
            if not statement:
                self.send_json(400, {"error": "Please state what you will do."})
                return

            ai_items, engine = generate_tasks_with_gemini(statement, employee_name, department)
            tasks = [
                {
                    "id": str(uuid.uuid4()),
                    "category": item["category"],
                    "title": item["title"],
                    "status": "pending",
                    "progress": 0,
                    "notes": "",
                    "resources": item["resources"],
                    "updatedAt": utc_now_iso(),
                }
                for item in ai_items
            ]
            plan = {
                "id": str(uuid.uuid4()),
                "employeeName": employee_name,
                "department": department,
                "statement": statement,
                "dateLabel": ordinal_date_label(),
                "engine": engine,
                "createdAt": utc_now_iso(),
                "tasks": tasks,
            }
            store = read_store()
            store["plans"].insert(0, plan)
            write_store(store)
            self.send_json(201, {"plan": enrich_plan(plan)})
            return

        res_match = re.fullmatch(r"/api/tasks/([^/]+)/resources", parsed.path)
        if res_match:
            task_id = res_match.group(1)
            title = str(body.get("title", "")).strip()
            if not title:
                self.send_json(400, {"error": "Resource title is required."})
                return
            resource = {
                "id": str(uuid.uuid4()),
                "title": title,
                "url": str(body.get("url", "")).strip() or "#",
                "kind": str(body.get("kind", "")).strip() or "reference",
                "description": str(body.get("description", "")).strip(),
            }
            store = read_store()
            for plan in store["plans"]:
                for task in plan["tasks"]:
                    if task["id"] == task_id:
                        task.setdefault("resources", []).append(resource)
                        task["updatedAt"] = utc_now_iso()
                        write_store(store)
                        self.send_json(201, {"resource": resource, "task": task})
                        return
            self.send_json(404, {"error": "Task not found"})
            return

        self.send_json(404, {"error": "Endpoint not found"})

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        task_match = re.fullmatch(r"/api/tasks/([^/]+)", parsed.path)
        if not task_match:
            self.send_json(404, {"error": "Endpoint not found"})
            return

        task_id = task_match.group(1)
        try:
            body = self.read_json_body()
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Invalid JSON body"})
            return

        store = read_store()
        for plan in store["plans"]:
            for task in plan["tasks"]:
                if task["id"] == task_id:
                    if "status" in body and body["status"] in ("pending", "in_progress", "completed"):
                        task["status"] = body["status"]
                        if body["status"] == "completed" and "progress" not in body:
                            task["progress"] = 100
                        elif body["status"] == "pending" and "progress" not in body:
                            task["progress"] = 0
                        elif body["status"] == "in_progress" and task.get("progress", 0) in (0, 100) and "progress" not in body:
                            task["progress"] = 50
                    if "progress" in body:
                        pct = max(0, min(100, int(body["progress"])))
                        task["progress"] = pct
                        if pct == 100:
                            task["status"] = "completed"
                        elif pct > 0 and task["status"] == "pending":
                            task["status"] = "in_progress"
                        elif pct == 0 and task["status"] == "completed":
                            task["status"] = "pending"
                    if "notes" in body:
                        task["notes"] = str(body["notes"])
                    if "title" in body and str(body["title"]).strip():
                        task["title"] = str(body["title"]).strip()
                    task["updatedAt"] = utc_now_iso()
                    write_store(store)
                    self.send_json(200, {"task": task, "planStats": compute_plan_stats(plan)})
                    return

        self.send_json(404, {"error": "Task not found"})

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        plan_match = re.fullmatch(r"/api/plans/([^/]+)", parsed.path)
        if plan_match:
            plan_id = plan_match.group(1)
            store = read_store()
            before = len(store["plans"])
            store["plans"] = [p for p in store["plans"] if p["id"] != plan_id]
            if len(store["plans"]) == before:
                self.send_json(404, {"error": "Plan not found"})
                return
            write_store(store)
            self.send_json(200, {"ok": True})
            return

        task_match = re.fullmatch(r"/api/tasks/([^/]+)", parsed.path)
        if task_match:
            task_id = task_match.group(1)
            store = read_store()
            for plan in store["plans"]:
                before = len(plan["tasks"])
                plan["tasks"] = [t for t in plan["tasks"] if t["id"] != task_id]
                if len(plan["tasks"]) < before:
                    write_store(store)
                    self.send_json(200, {"ok": True, "planStats": compute_plan_stats(plan)})
                    return
            self.send_json(404, {"error": "Task not found"})
            return

        self.send_json(404, {"error": "Endpoint not found"})


def main() -> None:
    load_env(BASE_DIR / ".env")
    host = os.environ.get("HOST", "0.0.0.0" if os.environ.get("RENDER") or os.environ.get("RAILWAY_ENVIRONMENT") else "127.0.0.1")
    port = int(os.environ.get("PORT", "3000"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"Employee Task Creator running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
