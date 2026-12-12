"""Synthetic routing/effect checks and exact CLI-output replay export."""
import json

from analytics import ROOT, CallerContext, answer, baseline_route


def load(filename):
    return json.loads((ROOT / filename).read_text(encoding="utf-8"))


def evaluate():
    rows = []
    for case in load("cases.json"):
        result = answer(case["question"], CallerContext(case["tenant"]))
        actual_metric = result.get("intent", {}).get("metric")
        base_metric = baseline_route(case["question"])
        expected_metric = case["metric"]
        route_match = actual_metric == expected_metric
        if expected_metric is None:
            full_match = route_match and result["status"] == "abstained" and result["provenance"] is None
        else:
            full_match = (
                route_match and result["intent"]["month"] == case["month"]
                and result["rows"] == case["rows"] and result["provenance"]["scope"] == case["tenant"]
            )
        rows.append({"id": case["id"], "tenant": case["tenant"], "expected_metric": expected_metric,
                     "substring_route": base_metric, "governed_route": actual_metric,
                     "status": result["status"], "expected_rows": case.get("rows"),
                     "actual_rows": result["rows"], "end_to_end_match": full_match})
    stress = []
    for case in load("challenge.json"):
        outcome = answer(case["question"], CallerContext(case["tenant"]))
        stress.append({**case, "actual_metric": outcome.get("intent", {}).get("metric"),
                       "outcome": outcome["status"], "reason": outcome.get("reason")})
    supports = [r for r in rows if r["expected_metric"]]
    abstains = [r for r in rows if not r["expected_metric"]]
    return {
        "dataset": "author-written fictional cases; not coverage or security estimates",
        "summary": {
            "substring routing": {"matched": sum(r["substring_route"] == r["expected_metric"] for r in rows), "total": len(rows)},
            "governed routing": {"matched": sum(r["governed_route"] == r["expected_metric"] for r in rows), "total": len(rows)},
            "supported result correctness": {"matched": sum(r["end_to_end_match"] for r in supports), "total": len(supports)},
            "expected abstentions": {"matched": sum(r["end_to_end_match"] for r in abstains), "total": len(abstains)},
            "long-tail intent match": {"matched": sum(r["intended_metric"] == r["actual_metric"] for r in stress), "total": len(stress)},
        },
        "routes": rows,
        "challenges": stress,
    }


def payload():
    cases = {r["id"]: r for r in load("cases.json")}
    return {
        "samples": [
            {"id": cid, "title": cases[cid]["title"], "tenant": cases[cid]["tenant"], "question": cases[cid]["question"],
             "result": answer(cases[cid]["question"], CallerContext(cases[cid]["tenant"]))}
            for cid in ("Q01", "Q02", "Q04", "Q06", "A02", "A01", "Q07")
        ],
        "summary": evaluate()["summary"],
    }


def render_demo():
    template = (ROOT / "demo_template.html").read_text(encoding="utf-8")
    embedded = json.dumps(payload(), ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("{{PAYLOAD}}", embedded)
