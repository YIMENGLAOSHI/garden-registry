#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""garden-registry 数据口径校验（零依赖，本地与 CI 通用）。

校验：
1. data/repos.csv：必需列、数值列可解析、仓库名去重；
2. data/summary.json：by_files / sink_hubs / source_hubs / orphans / redundant_pairs
   引用的仓名都必须在 repos.csv 内，且列表内无重复；
3. evidence/anchors.json：anchors / verification / falsification 三个键齐全；
4. docs/运营登记.md：状态表行数 = 标题声明仓数 = 汇总表合计，且汇总表各状态计数
   与状态表逐行统计一致（四态：open / waiting_data / waiting_external / complete）。
任一不符即以非零码退出。状态表与 repos.csv 的覆盖差异只作 NOTE 打印（两者是不同
日期的快照，不作为失败条件）。

用法：python3 tools/verify_registry.py
"""
import collections
import csv
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLUMNS = ["name", "n_files", "n_commits", "n_prs", "n_issues", "size_kb", "stars", "forks",
           "language", "created_at", "pushed_at", "readme_size", "out_links", "in_links"]
NUMERIC = ["n_files", "n_commits", "n_prs", "n_issues", "size_kb", "stars", "forks",
           "readme_size", "out_links", "in_links"]
STATES = ["open", "waiting_data", "waiting_external", "complete"]

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


def load_json(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


def table_rows(section):
    out = []
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if set("".join(cells)) <= set("-: ") or cells[0] in ("仓", "状态"):
            continue
        out.append(cells)
    return out


def section(text, heading_re):
    m = re.search(heading_re, text)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"\n## ", rest)
    return rest[:nxt.start()] if nxt else rest


def main():
    with open(os.path.join(ROOT, "data", "repos.csv"), encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    check(bool(rows), "data/repos.csv 为空")
    if rows:
        missing = [c for c in COLUMNS if c not in rows[0]]
        check(not missing, "data/repos.csv 缺列：%s" % missing)
    names = [r["name"] for r in rows]
    dup = sorted(n for n, c in collections.Counter(names).items() if c > 1)
    check(not dup, "data/repos.csv 仓库名重复：%s" % dup)
    check(all(n.strip() for n in names), "data/repos.csv 存在空仓库名")
    for r in rows:
        for c in NUMERIC:
            if c in r:
                try:
                    int(r[c])
                except (TypeError, ValueError):
                    errors.append("data/repos.csv %s.%s 非整数：%r" % (r["name"], c, r[c]))
    known = set(names)

    summary = load_json("data/summary.json")
    check(isinstance(summary, dict), "data/summary.json 必须是对象")
    for key in ("by_files", "sink_hubs", "source_hubs", "orphans"):
        vals = summary.get(key, [])
        check(len(vals) == len(set(vals)), "summary.json %s 有重复项" % key)
        unknown = sorted(set(vals) - known)
        check(not unknown, "summary.json %s 引用了 repos.csv 之外的仓：%s" % (key, unknown))
    for pair in summary.get("redundant_pairs", []):
        check(len(pair) == 3, "summary.json redundant_pairs 条目长度应为 3：%r" % (pair,))
        unknown = sorted(set(pair[1:]) - known)
        check(not unknown, "summary.json redundant_pairs 引用了 repos.csv 之外的仓：%s" % unknown)

    anchors = load_json("evidence/anchors.json")
    for k in ("anchors", "verification", "falsification"):
        check(k in anchors, "evidence/anchors.json 缺 %s" % k)

    with open(os.path.join(ROOT, "docs", "运营登记.md"), encoding="utf-8") as f:
        doc = f.read()
    head = re.search(r"## (\d+) 仓状态表（(\d{4}-\d{2}-\d{2})）", doc)
    check(bool(head), "docs/运营登记.md 未找到「N 仓状态表（日期）」标题")
    state_rows = []
    if head:
        declared = int(head.group(1))
        body = section(doc, r"## \d+ 仓状态表（\d{4}-\d{2}-\d{2}）")
        state_rows = table_rows(body)
        check(len(state_rows) == declared,
              "运营登记状态表行数 %d ≠ 标题声明 %d" % (len(state_rows), declared))
        tnames = [r[0] for r in state_rows]
        tdup = sorted(n for n, c in collections.Counter(tnames).items() if c > 1)
        check(not tdup, "运营登记状态表仓库名重复：%s" % tdup)
        actual = collections.Counter(r[2] for r in state_rows)
        bad = sorted(set(actual) - set(STATES))
        check(not bad, "运营登记状态表出现四态之外的状态：%s" % bad)
        sum_body = section(doc, r"## 汇总")
        sum_rows = table_rows(sum_body) if sum_body is not None else []
        declared_dist = {r[0].strip("* "): int(r[1]) for r in sum_rows}
        check(sum(declared_dist.values()) == declared,
              "运营登记汇总合计 %d ≠ 标题声明 %d" % (sum(declared_dist.values()), declared))
        for s in STATES:
            check(declared_dist.get(s, 0) == actual.get(s, 0),
                  "运营登记汇总 %s=%d ≠ 状态表实际 %d"
                  % (s, declared_dist.get(s, 0), actual.get(s, 0)))

    if errors:
        for e in errors:
            print("FAIL: %s" % e, file=sys.stderr)
        return 1

    tnames = {r[0] for r in state_rows}
    missing_in_csv = sorted(tnames - known)
    if missing_in_csv:
        print("NOTE: 状态表有 %d 仓不在 data/repos.csv（快照日期不同）：%s"
              % (len(missing_in_csv), missing_in_csv))
    print(json.dumps({"csv_rows": len(rows),
                      "summary_by_files": len(summary.get("by_files", [])),
                      "redundant_pairs": len(summary.get("redundant_pairs", [])),
                      "state_table_rows": len(state_rows),
                      "state_table_by_state": {s: sum(1 for r in state_rows if r[2] == s)
                                               for s in STATES}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
