#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""garden-registry 数据口径校验（零依赖，本地与 CI 通用）。

校验：
1. data/repos.csv：必需列、数值列可解析、仓库名去重；
2. data/summary.json：by_files / sink_hubs / source_hubs / orphans / redundant_pairs
   引用的仓名都必须在 repos.csv 内，且列表内无重复；
3. data/summary.json 的脚本派生部分必须能由 repos.csv 复算（by_files 排序、枢纽、
   孤岛、stars/forks 求和、链接图出入度守恒），防止手改生成表体；
4. data/summary.json 的 snapshot 与 evidence/anchors.json 的 anchors.harvest：
   记录版本 / 来源 / 许可 / sha256，且 sha256 与行数对得上 data/repos.csv；
5. evidence/anchors.json：anchors / verification / falsification 三个键齐全；
6. docs/运营登记.md：状态表行数 = 标题声明仓数 = 汇总表合计，且汇总表各状态计数
   与状态表逐行统计一致（四态：open / waiting_data / waiting_external / complete；
   补录行证据不足时允许显式标记「未定」，但未定行同样必须在汇总表计数并核对一致，
   不允许把无法核验的仓硬塞进四态）。
任一不符即以非零码退出。状态表与 repos.csv 的覆盖差异只作 NOTE 打印（两者是不同
日期的快照，不作为失败条件）。

用法：python3 tools/verify_registry.py
"""
import collections
import csv
import hashlib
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
# 「未定」不是第五个运营状态，而是补录行证据不足时的显式占位标记（见 docstring 第 6 条）。
MARKERS = STATES + ["未定"]
# 枢纽阈值与 tools/harvest_repos.py 一致（docs/数据分析报告-2026-12-11.md：被/引用 ≥6 个仓）
HUB_MIN = 6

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
    with open(os.path.join(ROOT, "data", "repos.csv"), "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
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
    seen_pairs = set()
    for pair in summary.get("redundant_pairs", []):
        check(len(pair) == 3, "summary.json redundant_pairs 条目长度应为 3：%r" % (pair,))
        unknown = sorted(set(pair[1:]) - known)
        check(not unknown, "summary.json redundant_pairs 引用了 repos.csv 之外的仓：%s" % unknown)
        if len(pair) == 3:
            check(pair[0] >= 0.8, "summary.json redundant_pairs 相似度低于 0.8：%r" % (pair,))
            check(pair[1] < pair[2], "summary.json redundant_pairs 仓对未按仓名升序：%r" % (pair,))
            check((pair[1], pair[2]) not in seen_pairs,
                  "summary.json redundant_pairs 重复仓对：%r" % (pair,))
            seen_pairs.add((pair[1], pair[2]))

    # 脚本派生部分必须能由 repos.csv 复算（tools/harvest_repos.py 的口径）
    check(summary.get("by_files") == [r["name"] for r in
                                      sorted(rows, key=lambda r: (-int(r["n_files"]), r["name"]))],
          "summary.json by_files 与 repos.csv 派生排序（-n_files, name）不一致")
    check(summary.get("sink_hubs") == sorted(r["name"] for r in rows
                                             if int(r["in_links"]) >= HUB_MIN),
          "summary.json sink_hubs 与 in_links >= %d 的派生结果不一致" % HUB_MIN)
    check(summary.get("source_hubs") == sorted(r["name"] for r in rows
                                               if int(r["out_links"]) >= HUB_MIN),
          "summary.json source_hubs 与 out_links >= %d 的派生结果不一致" % HUB_MIN)
    check(summary.get("orphans") == sorted(r["name"] for r in rows
                                           if int(r["out_links"]) == 0 and int(r["in_links"]) == 0),
          "summary.json orphans 与出入度均为 0 的派生结果不一致")
    check(summary.get("stars") == sum(int(r["stars"]) for r in rows),
          "summary.json stars 与 repos.csv 求和不一致")
    check(summary.get("forks") == sum(int(r["forks"]) for r in rows),
          "summary.json forks 与 repos.csv 求和不一致")
    total_out = sum(int(r["out_links"]) for r in rows)
    total_in = sum(int(r["in_links"]) for r in rows)
    check(total_out == total_in,
          "repos.csv 链接图不守恒：out_links 合计 %d ≠ in_links 合计 %d" % (total_out, total_in))

    snap = summary.get("snapshot")
    check(isinstance(snap, dict), "summary.json 缺 snapshot（快照版本/来源/许可/sha256）")
    if isinstance(snap, dict):
        for k in ("script", "version", "generated_at", "source", "scope", "license", "rows",
                  "repos_csv_sha256"):
            check(snap.get(k) not in (None, ""), "summary.json snapshot 缺 %s" % k)
        check(snap.get("rows") == len(rows),
              "summary.json snapshot.rows %r ≠ repos.csv 行数 %d" % (snap.get("rows"), len(rows)))
        check(snap.get("repos_csv_sha256") == digest,
              "summary.json snapshot.repos_csv_sha256 与 data/repos.csv 不符")

    anchors = load_json("evidence/anchors.json")
    for k in ("anchors", "verification", "falsification"):
        check(k in anchors, "evidence/anchors.json 缺 %s" % k)
    harvest = (anchors.get("anchors") or {}).get("harvest")
    check(isinstance(harvest, list) and len(harvest) == 1,
          "evidence/anchors.json anchors.harvest 应为单条快照锚点")
    if isinstance(harvest, list) and harvest:
        check(harvest[0].get("repos_csv_sha256") == digest,
              "anchors.json anchors.harvest 的 sha256 与 data/repos.csv 不符")
        check(harvest[0].get("rows") == len(rows),
              "anchors.json anchors.harvest.rows 与 repos.csv 行数不符")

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
        bad = sorted(set(actual) - set(MARKERS))
        check(not bad, "运营登记状态表出现允许标记（四态/未定）之外的状态：%s" % bad)
        sum_body = section(doc, r"## 汇总")
        sum_rows = table_rows(sum_body) if sum_body is not None else []
        declared_dist = {r[0].strip("* "): int(r[1]) for r in sum_rows}
        check(sum(declared_dist.values()) == declared,
              "运营登记汇总合计 %d ≠ 标题声明 %d" % (sum(declared_dist.values()), declared))
        bad_sum = sorted(set(declared_dist) - set(MARKERS))
        check(not bad_sum, "运营登记汇总表出现允许标记（四态/未定）之外的行：%s" % bad_sum)
        for s in MARKERS:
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
                                               for s in MARKERS}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
