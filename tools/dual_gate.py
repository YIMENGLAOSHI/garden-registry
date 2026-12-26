#!/usr/bin/env python3
"""REPRO-004 dual-gate checker.

reproduced = numeric_match AND execution_audit_passed

    python tools/dual_gate.py --input manifest.json [--json]
Exit codes: 0 both gates pass, 1 single gate only, 2 fail, 3 usage error.
"""
import argparse
import json
import sys


def check_numeric(n):
    if not n:
        return False, ["numeric_match block missing"]
    blockers = []
    if not n.get("target_metrics"):
        blockers.append("no target_metrics")
    if n.get("tolerance") in (None, ""):
        blockers.append("no tolerance declared")
    if n.get("achieved") is not True:
        blockers.append("achieved is not true")
    return (not blockers), blockers


def check_audit(a):
    if not a:
        return False, ["execution_audit block missing"]
    blockers = []
    metrics = a.get("auditor_metrics") or {}
    if not metrics.get("precision") and not metrics.get("recall"):
        blockers.append("auditor_metrics missing: audit result cannot be trusted without precision/recall")
    for field, label in (("log_ok", "run log (no per-iteration timing)"),
                         ("mtime_ok", "output mtime outside run window"),
                         ("hash_ok", "artifact hash missing or mismatched"),
                         ("provenance_ok", "numbers not traceable to this run")):
        if a.get(field) is not True:
            blockers.append("%s -> %s" % (field, label))
    return (not blockers), blockers


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        with open(args.input, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        sys.stderr.write("cannot read %s: %s\n" % (args.input, e))
        return 3
    if not isinstance(m, dict):
        sys.stderr.write("manifest must be a JSON object\n")
        return 3

    num_ok, num_blockers = check_numeric(m.get("numeric_match"))
    aud_ok, aud_blockers = check_audit(m.get("execution_audit"))

    if num_ok and aud_ok:
        gate, code = "both", 0
    elif num_ok or aud_ok:
        gate, code = ("numeric_only" if num_ok else "audit_only"), 1
    else:
        gate = "none"
        code = 2

    provenance_fail = bool((m.get("execution_audit") or {}).get("provenance_ok") is not True)
    if provenance_fail:
        code = 2

    out = {
        "protocol": "REPRO-004",
        "paper": m.get("paper"),
        "numeric_match": num_ok,
        "execution_audit": aud_ok,
        "reproduced": bool(num_ok and aud_ok),
        "gate": gate,
        "blockers": num_blockers + aud_blockers,
        "artifact": m.get("artifact", {}),
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("reproduced: %s (gate=%s)" % (out["reproduced"], gate))
        for b in out["blockers"]:
            print("  blocker: " + b)
    return code


if __name__ == "__main__":
    sys.exit(main())
