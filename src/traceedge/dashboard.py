from __future__ import annotations

import html
import sqlite3
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _rows(connection: sqlite3.Connection, sql: str) -> list[tuple]:
    try:
        return connection.execute(sql).fetchall()
    except sqlite3.Error:
        return []


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return '<p class="empty">No records yet.</p>'
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def build_report(
    db_path: str | Path = "traceedge-agent.db",
    out_path: str | Path = "traceedge-report.html",
) -> dict[str, Any]:
    """Render a read-only investigation report from the SQLite store."""
    connection = sqlite3.connect(str(db_path))
    try:
        evaluations = _rows(
            connection,
            """SELECT classification, claimed_success, actual_success,
                      false_success, confidence, created_at
               FROM evaluations ORDER BY created_at DESC LIMIT 100""",
        )
        traces = _rows(
            connection,
            """SELECT agent_name, trace_id, started_at, final_status
               FROM traces ORDER BY started_at DESC LIMIT 100""",
        )
        regressions = _rows(
            connection,
            """SELECT expected_classification, substr(cassette_hash, 1, 12),
                      created_at FROM regressions ORDER BY created_at DESC LIMIT 100""",
        )
        certificates = _rows(
            connection,
            """SELECT agent_version, verdict, substr(signature, 1, 16),
                      created_at FROM certificates ORDER BY created_at DESC LIMIT 100""",
        )
        assurance = _rows(
            connection,
            """SELECT passed, count(*) FROM assurance_runs GROUP BY passed""",
        )
        evidence = _rows(connection, "SELECT count(*) FROM evidence")
        events = _rows(
            connection,
            """SELECT event_type, status, span_id, payload, timestamp
               FROM events ORDER BY timestamp DESC LIMIT 50""",
        )
    finally:
        connection.close()

    false_successes = sum(1 for row in evaluations if row[3])
    passed = sum(count for passed_flag, count in assurance if passed_flag)
    failed = sum(count for passed_flag, count in assurance if not passed_flag)
    evidence_count = evidence[0][0] if evidence else 0

    summary = [
        ("Evaluations", len(evaluations)),
        ("False successes", false_successes),
        ("Traces", len(traces)),
        ("Regression cases", len(regressions)),
        ("Certificates", len(certificates)),
        ("Assurance runs (pass/fail)", f"{passed}/{failed}"),
        ("Evidence records", evidence_count),
    ]
    cards = "".join(
        f'<div class="card"><div class="value">{_esc(value)}</div>'
        f'<div class="label">{_esc(label)}</div></div>'
        for label, value in summary
    )

    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TraceEdge Report</title>
<style>
  :root {{ --bg:#f7f8fa; --fg:#1c2430; --muted:#667085; --card:#ffffff; --line:#e4e7ec; --accent:#0b6bcb; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg:#0f141a; --fg:#e6e8eb; --muted:#98a2b3; --card:#161d25; --line:#2a3441; --accent:#5aa9ff; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:32px; background:var(--bg); color:var(--fg);
         font:14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }}
  h1 {{ font-size:22px; margin:0 0 4px; }}
  h2 {{ font-size:16px; margin:32px 0 12px; }}
  .sub {{ color:var(--muted); margin:0 0 24px; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:12px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px 16px; }}
  .value {{ font-size:22px; font-weight:600; color:var(--accent); }}
  .label {{ color:var(--muted); font-size:12px; margin-top:2px; }}
  table {{ width:100%; border-collapse:collapse; background:var(--card);
           border:1px solid var(--line); border-radius:8px; overflow:hidden; }}
  th, td {{ text-align:left; padding:8px 12px; border-bottom:1px solid var(--line);
            vertical-align:top; word-break:break-word; }}
  th {{ font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }}
  tr:last-child td {{ border-bottom:none; }}
  .empty {{ color:var(--muted); font-style:italic; }}
  footer {{ margin-top:40px; color:var(--muted); font-size:12px; }}
</style>
</head>
<body>
<h1>TraceEdge Report</h1>
<p class="sub">Read-only investigation view - generated from <code>{_esc(db_path)}</code></p>
<div class="cards">{cards}</div>

<h2>Evaluations</h2>
{_table(
    ["Classification", "Claimed", "Actual", "False success", "Confidence", "Created"],
    [list(row) for row in evaluations],
)}

<h2>Regressions compiled from incidents</h2>
{_table(
    ["Expected classification", "Cassette hash", "Created"],
    [list(row) for row in regressions],
)}

<h2>Assurance certificates</h2>
{_table(
    ["Agent version", "Verdict", "Signature", "Created"],
    [list(row) for row in certificates],
)}

<h2>Traces</h2>
{_table(
    ["Agent", "Trace ID", "Started", "Final status"],
    [list(row) for row in traces],
)}

<h2>Recent events</h2>
{_table(
    ["Event type", "Status", "Span", "Payload", "Timestamp"],
    [list(row) for row in events],
)}

<footer>TraceEdge - evidence-grounded agent assurance - read-only report</footer>
</body>
</html>
"""
    destination = Path(out_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(document, encoding="utf-8")
    return {
        "out_path": str(destination),
        "evaluations": len(evaluations),
        "false_successes": false_successes,
        "traces": len(traces),
        "regressions": len(regressions),
        "certificates": len(certificates),
    }


ALLOWED_SUFFIXES = frozenset(
    {".html", ".htm", ".css", ".js", ".mjs", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".json", ".txt", ".md", ".woff", ".woff2"}
)


def serve(
    directory: str | Path = ".",
    port: int = 8000,
    host: str = "127.0.0.1",
    index: str = "traceedge-report.html",
) -> ThreadingHTTPServer:
    """Serve the report read-only over HTTP (stdlib only).

    Only report-like files are served and directory listings are disabled, so
    pointing this at a working tree cannot leak databases, keys or dotfiles.
    """
    root = str(Path(directory).resolve())

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=root, **kwargs)

        def do_GET(self):
            if self.path in ("", "/"):
                self.path = f"/{index}"
            relative = urllib.parse.unquote(urllib.parse.urlparse(self.path).path).lstrip("/")
            parts = Path(relative).parts
            if any(part.startswith(".") for part in parts) or (
                Path(relative).suffix.lower() not in ALLOWED_SUFFIXES
            ):
                self.send_error(404, "not found")
                return
            super().do_GET()

        def list_directory(self, path):  # noqa: ARG002 - stdlib hook
            self.send_error(403, "directory listing disabled")
            return None

        def do_POST(self):  # read-only: no write endpoints
            self.send_error(405, "read-only dashboard")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Serving read-only dashboard at http://{host}:{server.server_port}/")
    return server
