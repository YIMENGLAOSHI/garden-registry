#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""garden-registry 收割脚本：从 GitHub REST API 重刷 data/repos.csv，并重算派生部分。

零依赖（仅标准库）；公开数据即可运行，设 GITHUB_TOKEN / GH_TOKEN 可提高速率限制。
只写脚本派生的内容：data/repos.csv 整表、data/summary.json、evidence/anchors.json 的
anchors.harvest。docs/ 下的手写文档（含 docs/运营登记.md）与 README 不由本脚本改写。

列口径（已对 2026-12-11 快照逐行回放验证，36/37 行完全复现）：
- n_files     默认分支 tree 的 blob 数（recursive=1；被截断时逐层展开）
- n_commits   默认分支可达提交数（commits?per_page=1 的 Link rel=last）
- n_prs       全部状态 PR 数（pulls?state=all&per_page=1 的 Link rel=last）
- n_issues    全部状态 issue 数（issues?state=all 分页，剔除带 pull_request 的条目）
- size_kb / stars / forks / language / created_at / pushed_at  取 /repos/{owner}/{repo} 原值
- readme_size README 解码为 UTF-8 后的字符数（非字节数）
- out_links   README 中 github.com/<owner>/<name> 指向的快照内仓去重数（含自链）
- in_links    快照内 README 指向本仓的仓数（含自链）；故 sum(out_links) == sum(in_links)

派生口径：
- summary.by_files         全部行按 (-n_files, name) 排序
- summary.sink_hubs        in_links >= 6
- summary.source_hubs      out_links >= 6
- summary.orphans          out_links == 0 且 in_links == 0
- summary.stars / forks    求和
- summary.ci_fail / ci_none / ci_pending  默认分支 HEAD 的 check-runs 结论
- summary.redundant_pairs  目录名集合 Jaccard >= 0.8（原始值过滤，记录值四舍五入两位），
                           仓对内按仓名升序，列表按 (相似度, 仓A, 仓B) 降序
- summary.snapshot         本次快照的脚本 / 版本 / 时间 / 来源 / 许可 / sha256 / 未验证项
- anchors.harvest          同一快照的锚点（sha256 可对 data/repos.csv 复算）

用法：python3 tools/harvest_repos.py [--owner yimeng2026] [--prefix garden] [--out .] [--dry-run]
"""
import argparse
import base64
import collections
import csv
import datetime
import hashlib
import io
import itertools
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
VERSION = "1.0.0"
COLUMNS = ["name", "n_files", "n_commits", "n_prs", "n_issues", "size_kb", "stars", "forks",
           "language", "created_at", "pushed_at", "readme_size", "out_links", "in_links"]
HUB_MIN = 6
SIM_MIN = 0.8


def _retry_wait(headers, attempt):
    retry_after = headers.get("Retry-After")
    if retry_after and retry_after.isdigit():
        return min(int(retry_after), 300)
    reset = headers.get("X-RateLimit-Reset")
    if reset and reset.isdigit():
        return max(1, min(int(reset) - int(time.time()) + 1, 300))
    return 5 * (attempt + 1)


def _request(path, token):
    """返回 (body, headers)；404/409（资源不存在 / 空仓）按「取不到」返回 (None, {})。"""
    req = urllib.request.Request(API + path, headers={
        "User-Agent": "garden-registry-harvest",
        "Accept": "application/vnd.github+json",
        **({"Authorization": "Bearer " + token} if token else {})})
    last = None
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read(), r.headers
        except urllib.error.HTTPError as e:
            if e.code in (404, 409):
                return None, {}
            last = "HTTP %d" % e.code
            wait = _retry_wait(e.headers, attempt)
        except Exception as e:  # 网络层错误：退避重试
            last = "%s: %s" % (type(e).__name__, str(e)[:80])
            wait = 5 * (attempt + 1)
        time.sleep(wait)
    raise SystemExit("GitHub API 请求失败（已重试 6 次，%s）：%s" % (last, path))


def _get(path, token):
    body, _ = _request(path, token)
    return json.loads(body) if body else None


def _paginate(path, token):
    items, page = [], 1
    sep = "&" if "?" in path else "?"
    while True:
        batch = _get("%s%sper_page=100&page=%d" % (path, sep, page), token) or []
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def _count(path, token):
    sep = "&" if "?" in path else "?"
    body, headers = _request("%s%sper_page=1" % (path, sep), token)
    m = re.search(r'<[^>]*[?&]page=(\d+)>;\s*rel="last"', headers.get("Link") or "")
    return int(m.group(1)) if m else len(json.loads(body) if body else [])


def _tree(owner, name, ref, token):
    """默认分支 tree 的 (type, 末级名) 列表；recursive 结果被截断时逐层展开。"""
    base = "/repos/%s/%s/git/trees/" % (owner, name)
    top = _get(base + urllib.parse.quote(ref, safe="") + "?recursive=1", token)
    if top is None:
        return []
    if not top.get("truncated"):
        entries = top["tree"]
    else:
        entries, queue = [], [top["sha"]]
        while queue:
            sub = _get(base + queue.pop(), token) or {"tree": []}
            for e in sub["tree"]:
                if e["type"] == "tree":
                    queue.append(e["sha"])
                else:
                    entries.append(e)
    return [(e["type"], e["path"].rsplit("/", 1)[-1]) for e in entries]


def _readme(owner, name, token):
    rd = _get("/repos/%s/%s/readme" % (owner, name), token)
    if not rd or not rd.get("content"):
        return 0, ""
    text = base64.b64decode(rd["content"]).decode("utf-8", "replace")
    return len(text), text


def _ci(owner, name, ref, token):
    head = _get("/repos/%s/%s/commits/%s" % (owner, name, urllib.parse.quote(ref, safe="")),
                token)
    if not head:
        return "none"
    runs = (_get("/repos/%s/%s/commits/%s/check-runs" % (owner, name, head["sha"]), token)
            or {}).get("check_runs", [])
    if not runs:
        return "none"
    if any(r["status"] == "completed" and r.get("conclusion") != "success" for r in runs):
        return "fail"
    return "pending" if any(r["status"] != "completed" for r in runs) else "pass"


def _load_json(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _dump_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def harvest(owner, prefix, token, out):
    repos = {r["name"]: r for r in _paginate("/users/%s/repos?type=owner" % owner, token)}
    csv_path = os.path.join(out, "data", "repos.csv")
    previous = []
    if os.path.exists(csv_path):
        with open(csv_path, encoding="utf-8", newline="") as f:
            previous = list(csv.DictReader(f))
    old_summary = _load_json(os.path.join(out, "data", "summary.json")) or {}

    unverified = []
    scope = {n for n, r in repos.items() if n.startswith(prefix) and not r.get("private")}
    for r in previous:  # 既有快照里的非前缀仓（evidence-schema 等）继续纳管，避免静默丢行
        n = r["name"]
        if n in scope:
            continue
        if n in repos and not repos[n].get("private"):
            scope.add(n)
        else:
            unverified.append("%s: 既有快照仓在 API 中不可见，已从本次快照移除" % n)

    link_re = re.compile(r"github\.com/%s/([A-Za-z0-9._-]+)" % re.escape(owner), re.I)
    scope_lc = {n.lower(): n for n in scope}
    rows, dirs, outs, ci = [], {}, {}, {}
    for name in sorted(scope):
        repo = repos[name]
        ref = repo["default_branch"]
        entries = _tree(owner, name, ref, token)
        dirs[name] = {b for t, b in entries if t == "tree"}
        readme_size, text = _readme(owner, name, token)
        targets = {m.lower().removesuffix(".git") for m in link_re.findall(text)}
        outs[name] = {scope_lc[t] for t in targets if t in scope_lc}
        ci[name] = _ci(owner, name, ref, token)
        rows.append({
            "name": name,
            "n_files": sum(1 for t, _ in entries if t == "blob"),
            "n_commits": _count("/repos/%s/%s/commits?sha=%s"
                                % (owner, name, urllib.parse.quote(ref, safe="")), token),
            "n_prs": _count("/repos/%s/%s/pulls?state=all" % (owner, name), token),
            "n_issues": sum(1 for i in _paginate("/repos/%s/%s/issues?state=all" % (owner, name),
                                                 token) if "pull_request" not in i),
            "size_kb": repo["size"],
            "stars": repo["stargazers_count"],
            "forks": repo["forks_count"],
            "language": repo.get("language") or "",
            "created_at": repo["created_at"],
            "pushed_at": repo["pushed_at"],
            "readme_size": readme_size,
        })
    ins = collections.Counter(t for targets in outs.values() for t in targets)
    for r in rows:
        r["out_links"] = len(outs[r["name"]])
        r["in_links"] = ins[r["name"]]

    by_files = [r["name"] for r in sorted(rows, key=lambda r: (-r["n_files"], r["name"]))]
    sink_hubs = sorted(r["name"] for r in rows if r["in_links"] >= HUB_MIN)
    source_hubs = sorted(r["name"] for r in rows if r["out_links"] >= HUB_MIN)
    orphans = sorted(r["name"] for r in rows
                     if r["out_links"] == 0 and r["in_links"] == 0)
    pairs = []
    for a, b in itertools.combinations(sorted(dirs), 2):
        if not dirs[a] or not dirs[b]:  # 无目录结构的仓不参与结构相似度比较
            continue
        sim = len(dirs[a] & dirs[b]) / len(dirs[a] | dirs[b])
        if sim >= SIM_MIN:
            pairs.append((round(sim, 2), a, b))
    pairs.sort(reverse=True)

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    csv_bytes = buf.getvalue().encode("utf-8")
    digest = hashlib.sha256(csv_bytes).hexdigest()
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    unverified += ["%s: 默认分支 HEAD 的 check-runs 未全部完成，CI 结论未取得" % n
                   for n in sorted(k for k, v in ci.items() if v == "pending")]

    summary = {
        "redundant_pairs": [[s, a, b] for s, a, b in pairs],
        "sink_hubs": sink_hubs,
        "source_hubs": source_hubs,
        "orphans": orphans,
        "stars": sum(r["stars"] for r in rows),
        "forks": sum(r["forks"] for r in rows),
        "ci_fail": sorted(n for n, v in ci.items() if v == "fail"),
        "ci_none": sorted(n for n, v in ci.items() if v == "none"),
        "ci_pending": sorted(n for n, v in ci.items() if v == "pending"),
        "by_files": by_files,
        "snapshot": {
            "script": "tools/harvest_repos.py",
            "version": VERSION,
            "generated_at": now,
            "source": "GitHub REST API（api.github.com，公开仓库元数据）",
            "scope": "owner=%s；名称前缀 %s + 既有 repos.csv 已纳管仓" % (owner, prefix),
            "license": "MIT（本仓 LICENSE；数据为公开仓库元数据的派生快照）",
            "rows": len(rows),
            "repos_csv_sha256": digest,
            "unverified": unverified,
        },
    }

    anchors_path = os.path.join(out, "evidence", "anchors.json")
    anchors = _load_json(anchors_path) or {}
    anchors.setdefault("anchors", {})["harvest"] = [{
        "date": now[:10],
        "source": "GitHub REST API",
        "rows": len(rows),
        "repos_csv_sha256": digest,
    }]

    prev = {r["name"]: r for r in previous}
    cur = {r["name"]: r for r in rows}
    both = sorted(set(prev) & set(cur))
    report = {
        "rows": [len(previous), len(rows)],
        "added": sorted(set(cur) - set(prev)),
        "removed": sorted(set(prev) - set(cur)),
        "pushed_at_changed": sum(1 for n in both if cur[n]["pushed_at"] != prev[n]["pushed_at"]),
        "n_commits_changed": sum(1 for n in both
                                 if int(cur[n]["n_commits"]) != int(prev[n]["n_commits"])),
        "n_files_changed": sum(1 for n in both if int(cur[n]["n_files"]) != int(prev[n]["n_files"])),
        "summary": {
            "by_files": [len(old_summary.get("by_files", [])), len(by_files)],
            "redundant_pairs": [len(old_summary.get("redundant_pairs", [])), len(pairs)],
            "sink_hubs": [old_summary.get("sink_hubs", []), sink_hubs],
            "source_hubs": [old_summary.get("source_hubs", []), source_hubs],
            "orphans": [old_summary.get("orphans", []), orphans],
            "ci_fail": [old_summary.get("ci_fail", []), summary["ci_fail"]],
            "ci_none": [old_summary.get("ci_none", []), summary["ci_none"]],
            "ci_pending": [old_summary.get("ci_pending", []), summary["ci_pending"]],
        },
        "unverified": unverified,
        "repos_csv_sha256": digest,
    }
    return csv_bytes, summary, anchors, anchors_path, report


def main():
    ap = argparse.ArgumentParser(description="从 GitHub API 重刷 garden-registry 数据快照")
    ap.add_argument("--owner", default="yimeng2026")
    ap.add_argument("--prefix", default="garden")
    ap.add_argument("--out", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN")
                    or os.environ.get("GH_TOKEN") or "")
    ap.add_argument("--dry-run", action="store_true", help="只收割并打印差异，不写文件")
    a = ap.parse_args()

    csv_bytes, summary, anchors, anchors_path, report = harvest(a.owner, a.prefix, a.token, a.out)
    if not a.dry_run:
        with open(os.path.join(a.out, "data", "repos.csv"), "wb") as f:
            f.write(csv_bytes)
        _dump_json(os.path.join(a.out, "data", "summary.json"), summary)
        _dump_json(anchors_path, anchors)
    report["written"] = not a.dry_run
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
