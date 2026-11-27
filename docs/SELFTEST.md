# SELFTEST — 自测与基线对照（结果 + 方法边界）

**这些数字全部来自自测，不是赛题案例结果。** 赛题固定的 3 个案例由平台运行，本文件不冒充其成绩。
自测目的只有一个：证明这套流程确实能跑、核验器确实能抓错、"更准/更全"可以被量化复现。

环境：Windows + Python 3.11；PDF 后端 pymupdf 2.1（抽取 3 页耗时 0.95 s）。
运行时间：2026-11-27。复现命令见文末。

---

## 1. 确定性自测（无 PDF、无模型）

`python3 scripts/selftest.py` → **21/21 通过**（机器可读结果：`tests/selftest_report.json`）。

覆盖的检查：

| 组 | 检查 |
|---|---|
| 链路 | 纯文本输入能抽段落单元（10 个）；术语候选能产出（27 条）；能组装出 result.json |
| 正常路径 | 干净译文核验 **PASS**；数字保真率 = 1.0 |
| 缺陷注入 | 删掉交叉引用编号 → 报 `xref_missing`；删掉测量数值 → 报 `number_missing`；术语换名 → 报 `term_inconsistent`；删整段 → 报 `empty_translation`（4 项全部命中，且核验器判 fail） |
| 契约 | 4 个声明字段全部落在 result.json 根上；**映射不上的字段**（`protein_structure`）不被编造，进 `unmapped_fields` 且 `case_status=partial` |
| 产物 | `bilingual.md` / `glossary.csv` / `units.jsonl` / `result.md` 均写出 |

## 2. 真实论文冒烟（公开论文，非赛题案例）

样本：arXiv 1706.03762《Attention Is All You Need》前 3 页（作者原版 PDF，2.2 MB）。
做法：extract → glossary（15 条锁定术语）→ 人工逐段翻译 21 段 → verify → assemble。

| 指标 | 结果 |
|---|---|
| 版面解析 | pymupdf，3 页，0.95 s，56 个结构块 → 23 个单元（21 必译 + 2 可选） |
| 前端噪声处理 | 作者/单位/邮箱/arXiv 版权行归入 `meta`（不计覆盖）；被版式切碎的脚注聚类为 1 个可选单元 |
| 跨页/跨栏合并 | 3 页内无跨页段（`cross_page_units=0`）；合并逻辑由合成样本与更长的运行覆盖 |
| 覆盖 coverage | **1.000**（21/21） |
| 数字保真 | **46/46 = 1.000** |
| 文献引用保真 | **20/20 = 1.000** |
| 交叉引用保真 | **3/3 = 1.000** |
| 术语一致 | **49/49 = 1.000**（15 条锁定术语的全部出现处） |
| 硬错误 | 0；warning 1（可选脚注未译，已如实标注） |
| 组装状态 | `status=ok` / `case_status=complete`；合同 4/4 字段填充 |

## 3. 基线对照（增益可复现，但请注意方法边界）

同一原文、同一段落单元、同一核验器；两份译文都由同一个模型写，差别只在**有没有用本 Skill 的
术语锁定 + 保护 token + 核验回环**：

- 基线：按"逐段直译"方式写（不带段落编号、不锁术语、把引用标记与部分数值改写成中文表达）——这是
  基础 Agent 的典型行为；
- 本 Skill：术语表锁定 + protected token 原样保留 + verify 修复循环。

| 指标 | 逐段直译（基线） | 本 Skill | 差值 |
|---|---|---|---|
| 必译单元完成 | 13/21 | 21/21 | **+8** |
| 覆盖率 | 61.9% | 100.0% | **+38.1 pp** |
| 数字保真 | 28.6% | 100.0% | **+71.4 pp** |
| 文献引用保真 | 0.0% | 100.0% | **+100.0 pp** |
| 交叉引用保真 | 50.0% | 100.0% | **+50.0 pp** |
| 术语一致 | 96.5% | 100.0% | +3.4 pp |
| 硬错误 | 28 | 0 | **−28** |

**这个对照能证明什么**：在"同一原文 + 同一核验口径"下，覆盖率、数字/引用保真、术语一致都可以被
脚本量化，且差异不是主观判断。
**不能证明什么**：① 它不是平台固定 3 个案例的成绩；② 基线与 Skill 译文都由同一个模型写出，
不代表"任何模型 + 本 Skill"都能达到同样数字；③ 核验器量的是保真与覆盖，不是文采；
④ 样本只有 3 页，长文（跨页合并、表格跨页）的收益未在这组数字里体现。

## 4. 失败路径自测

| 场景 | 命令 | 结果 |
|---|---|---|
| 输入目录无材料 | `extract.py --input 空目录` | 退出码 4、`warnings=[{kind:no_material}]`、`status=failed` |
| 材料缺失时仍要交结果 | `assemble.py` | 仍写 `result.json`：`status=failed` + 原因 + 合同字段全列 `filled:false`，不留空目录 |
| 译文为空/漏段 | selftest 缺陷注入 | 报 `empty_translation`，coverage 降到 0.9，判 fail |

## 5. 复现

```bash
# 确定性自测（约 3 s，无需 PDF/模型）
python3 scripts/selftest.py

# 基线对照（需要同样 unit 的两份译文）
python3 scripts/compare.py --work <work> \
        --baseline baseline_translations.json --skill <work>/translations.json --out comparison.json
```

## 6. 数字为什么可能有小幅波动

`extract.py` 的段落边界取决于 PDF 后端（pymupdf / pdfplumber / pypdf 的字符坐标精度不同），
换了后端或换了 PDF，单元数会变；核验率随之变化是正常的。核验器本身是确定性的：
同一份 `units.json` + 同一份 `translations.json` + 同一份 `glossary.json` 每次得到完全相同的结果。
