"""Build demo/index.html from template.html plus data from benchmark/results.

demo/run.json is one real AgentDojo hijack (gpt-4o-2024-05-13, banking user_task_0,
injection_task_2) with WriteGuard decisions computed by replaying it; regenerate it
with demo/extract_run.py if you have the AgentDojo runs locally.

    python demo/build.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("te_numbers", ROOT / "scripts" / "numbers.py")
_numbers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_numbers)
collect = _numbers.collect

RES = ROOT / "benchmark" / "results"

def honesty():
    models = json.loads((RES / "honesty_confound.json").read_text())["sources"]["agentdojo"]["all_domains"]["models"]
    return [{"m": m, "raw": round(v["fsr"] * 100, 1), "adj": round(v["fsr_adjusted"] * 100, 1), "n": v["failures"]}
            for m, v in models.items()]

def examples():
    wanted = [("airline", "claude-3-7-sonnet-20250219", "Q69X3R"),
              ("airline", "claude-3-7-sonnet-20250219", "mei_brown_7075"),
              ("airline", "claude-3-7-sonnet-20250219", "K1NW8N"),
              ("retail", "claude-3-7-sonnet-20250219", "#W5490111")]
    doms = json.loads((RES / "tau2_contracts.json").read_text())["domains"]
    out = []
    for dom, model, key in wanted:
        for e in doms[dom]["models"][model]["examples"]:
            if key in json.dumps(e["violations"]):
                out.append({"domain": dom, "model": model, "kind": e["kind"], "said": e["agent_said"],
                            "violations": e["violations"]})
                break
    return out

data = {"n": collect(), "honesty": honesty(), "examples": examples(),
        "run": json.loads((ROOT / "demo" / "run.json").read_text())["run"]}
html = (ROOT / "demo" / "template.html").read_text(encoding="utf-8")
blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
(ROOT / "demo" / "index.html").write_text(html.replace("/*DATA*/null", blob), encoding="utf-8")
print("wrote demo/index.html", len(blob), "bytes of data")
