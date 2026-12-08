import threading
import urllib.request

from traceedge import AgentEvent, EventCollector, SQLiteStorage
from traceedge.agents import run_agent_demo
from traceedge.dashboard import build_report, serve


def test_report_contains_sections(tmp_path):
    db = tmp_path / "agent.db"
    run_agent_demo(str(db))
    out = tmp_path / "report.html"
    summary = build_report(db, out)

    page = out.read_text(encoding="utf-8")
    assert "TraceEdge Report" in page
    assert "unsupported_success_claim" in page
    assert "Assurance certificates" in page
    assert "Regressions compiled from incidents" in page
    assert summary["false_successes"] == 1
    assert summary["certificates"] == 1


def test_report_escapes_untrusted_payloads(tmp_path):
    db = tmp_path / "evil.db"
    storage = SQLiteStorage(str(db))
    collector = EventCollector(storage)
    collector.emit(
        AgentEvent(
            trace_id="t1",
            span_id="s1",
            event_type="tool_call",
            payload={"note": '<script>alert("xss")</script>'},
        )
    )
    storage.close()

    out = tmp_path / "report.html"
    build_report(db, out)
    page = out.read_text(encoding="utf-8")
    assert '<script>alert("xss")</script>' not in page
    assert "&lt;script&gt;" in page


def test_serve_is_read_only(tmp_path):
    (tmp_path / "index.html").write_text("hello", encoding="utf-8")
    server = serve(tmp_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/index.html"
        with urllib.request.urlopen(url, timeout=5) as response:
            assert response.read() == b"hello"
        request = urllib.request.Request(url, data=b"x", method="POST")
        try:
            urllib.request.urlopen(request, timeout=5)
            raise AssertionError("POST should be rejected")
        except urllib.error.HTTPError as exc:
            assert exc.code == 405
    finally:
        server.shutdown()
        server.server_close()
