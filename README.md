# garden-registry · 千界花园运营层


> [!NOTE]
> **📌 仓库状态** · 🟢 活跃 · `Markdown` · 最近推送 2026-12-25 · 提交历史见 [commits](https://github.com/YIMENGLAOSHI/garden-registry/commits/main) · **门户与治理**
> 🏠 [账户主页](https://github.com/YIMENGLAOSHI) ｜ 🗂 [全目录 garden-index](https://github.com/YIMENGLAOSHI/garden-index) ｜ 📜 [运营登记 garden-registry](https://github.com/YIMENGLAOSHI/garden-registry)

> **本仓合并了原 self-audit + evidence-chain 三仓职能**（响应数据分析 2026-12-11：三者结构 Jaccard=1.00 完全同构，分立无价值）。

## 内容
- `docs/运营登记.md`：34 仓四态状态机 + 数据现实
- `docs/自我审计报告.md`：dogfooding 判定的主张清单（原 garden-self-audit）
- `docs/数据分析报告-2026-12-11.md`：GitHub API 全仓收割分析
- `docs/真实链接图.md`：README 内链 Mermaid 图
- `data/repos.csv` / `data/summary.json`：分析原始数据
- `evidence/anchors.json`：DOI/commit/PR/audit 锚点（原 garden-evidence-chain）

## 为什么合并（数据驱动）

| 事实 | 数据 |
|---|---|
| 三仓文件数 | 全部 6 文件（骨架一致） |
| 三仓目录 Jaccard 相似度 | 1.00（完全同构） |
| 三仓平均 commits | 12–13（几乎无独立演化） |

三仓分立只增加治理成本、不增加信息量。合并后：
- **registry 从 6 文件 → 12 文件**（覆盖原三仓全部内容）
- 被吞并仓归档保留（可追溯）

## 归档说明

- [garden-self-audit（已归档）](https://github.com/YIMENGLAOSHI/garden-self-audit) → 已归档（archived）
- [garden-evidence-chain（已归档）](https://github.com/YIMENGLAOSHI/garden-evidence-chain) → 已归档（archived）

原 issue/PR/commit 记录永久保留在 GitHub；本仓文档为最新有效版本。

## 目录说明

| 目录 | 用途 |
|---|---|
| `data/` | `repos.csv` 全仓收割数据、`summary.json` 汇总 |
| `docs/` | 运营登记（四态状态机）、自我审计报告、数据分析报告、真实链接图 |
| `evidence/` | DOI / commit / PR / audit 锚点 |

## 复现命令

```bash
# 数据完整性校验（与 CI 一致）
python3 - <<'PY'
import csv, json
rows = list(csv.DictReader(open("data/repos.csv", encoding="utf-8")))
assert rows, "repos.csv empty"
need = ["name", "n_files", "n_commits", "language", "pushed_at"]
assert all(c in rows[0] for c in need), "repos.csv 缺列"
json.load(open("data/summary.json", encoding="utf-8"))
anchors = json.load(open("evidence/anchors.json", encoding="utf-8"))
for k in ("anchors", "verification", "falsification"):
    assert k in anchors, "anchors.json 缺 %s" % k
print("data OK (%d repos)" % len(rows))
PY
```

未在本机验证：无。

## 🔗 关联项目（千界花园）

| 项目 | 关系 |
|---|---|
| [garden-meta-audit](https://github.com/YIMENGLAOSHI/garden-meta-audit) | 元审计 |
| [garden-index](https://github.com/YIMENGLAOSHI/garden-index) | 总目录 |

**完整目录**：[garden-index](https://github.com/YIMENGLAOSHI/garden-index)

---

**跨线连接层**：[映射表](https://github.com/YIMENGLAOSHI/garden-crosswalk) · [领域模板](https://github.com/YIMENGLAOSHI/garden-templates) · [端到端演示](https://github.com/YIMENGLAOSHI/garden-demo) · [总索引](https://github.com/YIMENGLAOSHI/garden-index)

## 外部存档 DOI（与 docs/真实链接图.md 同步；2026-12-12 核对自 Zenodo 实取清单）

| 记录 | concept DOI（永久） | 当前最新版 |
|---|---|---|
| TOE-SYLVA 旗舰 | 10.5281/zenodo.24777433 | 24777434 |
| MCIA | 10.5281/zenodo.24890162 | 24890163 |
| VEA | 10.5281/zenodo.24921972 | 24942211 |
| SVA | 10.5281/zenodo.24940147 | 24942434 |
| RIA 总纲 | 10.5281/zenodo.24912321 | v1.11 = 25056975 |
| VCIA | 10.5281/zenodo.24977983 | v1.1 = 24989486 |
| Null-registry | 10.5281/zenodo.25057129 | 25057130 |
| 预印本《When the Auditor Is Wrong》 | 10.5281/zenodo.25078290 | v4 = 25091484 |
| **Bloom 母带音频存档** | **10.5281/zenodo.25119733** | **v2 = 25124190**（CC BY-NC 4.0，27 文件 1.02GB） |
- PACKS 工程模块包：概念 DOI 10.5281/zenodo.25142555 → **v1.1 = 10.5281/zenodo.25142937**（43 文件 2.0MB，六套模块：储能舱/泵房/变电所/数据中心/充电站/洁净手术室，CC BY 4.0；v1.0=25142556）
