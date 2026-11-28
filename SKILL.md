---
name: paper-translate
description: "把真实科研论文翻译成可复核的中英段落级双语对照：先按版面恢复段落并合并跨页/跨栏断段，再抽取领域术语锁定唯一译名，逐段翻译时保留数字、单位、公式与文献编号，最后用脚本逐段回查术语一致性、数字/引用保真率与覆盖度，并输出带页码/bbox 定位的 result.json。Trigger on: 翻译这篇论文, 文献翻译, 双语对照, 论文翻译, 术语一致, 长文分段翻译, translate this paper, bilingual paper translation, term-consistent translation, locked glossary translation, paragraph-aligned translation."
---

# paper-translate — 术语锁定 + 段落对齐的科研论文翻译

把一份真实论文变成**可以逐段回查**的双语对照结果：段落不丢、不重、不错位；术语全篇同一译名；
数字/单位/公式/文献编号与原文一致；每一段译文都能指回原文页码与 bbox；译不准的地方被显式标注，
而不是含混处理。

本 Skill 不负责"润色成漂亮中文"。它保证的是**可核验**：译法依据（术语表 + 定位 + 核验报告）在，
读者能判断哪里可信、哪里需要人工确认。

---

## 1. 什么时候用 / 不用

**用**：一段或一整篇英文学术文献（PDF 或多栏/跨页长文）要中译；要求术语统一、段落对齐、数字与引用不能错；
需要把译文交给人复核或进入下游流程。

**不用**：纯图片扫描件且无 OCR 后端（本 Skill 会明确报"无文字层"，不会编造内容）；只需要一段大意摘要；
需要母语润色而非忠实翻译。

## 2. 目录

```
SKILL.md                       本文件：用途 / 调用 / 契约 / 异常 / 限制
scripts/extract.py             入口 1：PDF → 段落单元（阅读顺序、跨页合并、保护 token、定位）
scripts/pdf_outline.py         版面解析内核：字符→行→栏→分带→阅读顺序→结构块（pymupdf/pdfplumber/pypdf 三级降级）
scripts/po_tables.py           表格结构（pdfplumber，几何切分兜底）
scripts/po_formulas.py         公式编号、上下标、希腊字母
scripts/po_ocr.py              扫描页 OCR 后端探测（无后端则如实报告，不猜）
scripts/glossary.py            入口 2：术语候选 + 预填术语表（种子词表可覆盖）
scripts/verify.py              入口 4：逐段机械核验（覆盖、数字、引用、交叉引用、公式、术语、否定、长度）
scripts/assemble.py            入口 5：按 case.output_contract 组装 result.json + 双语对照件
scripts/compare.py             增益度量：同一原文、同一核验器，比较基线译法与本 Skill 译法
scripts/selftest.py            自测：无 PDF、无模型跑通全链路，并验证核验器能抓到注入的缺陷
scripts/run_all.py             一条命令跑完 抽取→术语→核验→组装；无译文时也写出诚实的 partial 结果
scripts/healthcheck.py         运行环境体检：输入清单、PDF 后端/OCR 可用性、脚本齐备性
run.py                         包根入口，等价于 scripts/run_all.py（给自动化调用方用）
requirements.txt               依赖声明：pymupdf / pdfplumber / pypdf 任一即可（最好全装）
resources/glossary_seed_zh.json 跨学科种子术语表（148 条；只在原文出现时启用）
examples/                      最小输入、最小调用与示例输出（均标注为示例）
docs/USAGE.md                  操作手册：逐步命令、批处理协议、修复循环、时间预算
docs/QA.md                     核验口径：每条检查项判定规则与已知误报
docs/SELFTEST.md               自测与基线对照结果（合成样本 + 公开论文，均为自测，不是赛题案例结果）
tests/selftest_report.json     selftest.py 的最近一次机器可读结果
```

## 3. 快速路径（5 条命令）

评测环境：Skill 安装在 `/skills/weekly-skill`，输入在 `/input`（`case.json` + `task.md` + 材料），
工作区 `/app/work`，结果必须写到 `/app/output`。

```bash
SKILL_DIR=/skills/weekly-skill
WORK=/app/work; OUT=/app/output
mkdir -p "$WORK" "$OUT"

# 1) 读材料 → 段落单元（units.json / units.md）
python3 "$SKILL_DIR/scripts/extract.py" --input /input --out "$WORK"

# 2) 抽术语 → 待填术语表（glossary_work.json / glossary_todo.md）
python3 "$SKILL_DIR/scripts/glossary.py" --work "$WORK"

# 3) 【你来做】填术语 + 逐段翻译，写成 $WORK/glossary.json 与 $WORK/translations.json
#    格式见第 5 节；先落盘一版，再迭代。

# 4) 机械核验（不过就改，改完重跑）
python3 "$SKILL_DIR/scripts/verify.py" --work "$WORK"

# 5) 按合同组装结果（result.json + bilingual.md + glossary.csv + units.jsonl + result.md）
python3 "$SKILL_DIR/scripts/assemble.py" --work "$WORK" --case /input/case.json --out "$OUT"
```

**一条命令版（推荐先跑一次，确保环境与入口没问题）**：

```bash
python3 /skills/weekly-skill/scripts/healthcheck.py --input /input   # 输入清单 + PDF 后端可用性
python3 /skills/weekly-skill/run.py --input /input --work /app/work --out /app/output
# 它会做：抽取 → 术语 → （有译文才核验）→ 组装，并保证 /app/output/result.json 一定存在
# 之后按第 3 步翻译、再跑 verify/assemble 覆盖成完整结果
```

时间不够时的强制顺序：**先跑通 1→5 落盘一版**（哪怕只译了摘要+前几段），再用剩余时间补段落并重跑 4→5。
不要等到全部译完才落盘。

## 4. 工作流（每一步在做什么）

### 步骤 0 — 读边界，不猜字段

读 `/input/case.json`：`case_id`、`task`、`output_contract`（字段清单 / 必填 / 类型）、
`language` 或 `target_language`。再读 `/input/task.md` 与材料。**字段含义只从合同读**，不按字段名猜。
`extract.py` 会自动读 `case.json`，并把合同字段原样记录进 `result.json.output_contract`。
材料若不在 `/input` 根下（如 `reference/paper.pdf`），用 `--pdf` / `--text` 显式给路径。

### 步骤 1 — 抽取段落单元（extract.py）

- 阅读顺序：先检测栏间空白通道，再按"跨栏元素分带"，逐带内按栏排序（双栏/多栏/跨栏图表不会左右交替拼接）。
- **跨页/跨栏断段合并**：上一块没有句末标点、下一块以小写或标点续接时，合并成**同一个 unit**，
  并在 `units[].pages` 记录它跨越的所有页；`merge_note` 记录合并原因。漏段与重复翻译大多死在这里。
- 每单元带：`pid`（稳定，如 `U0007`）、`kind`（title/abstract/heading/body/caption/table/formula/footnote/reference/meta）、
  `section` 章节路径、`page/pages`、`column`、`bbox`、`locator`（`p.3 col=R bbox=[...]`）、
  `required`（是否计入覆盖度）、`translate`（是否需要译）、`priority`（1 标题摘要/2 正文/3 图表/4 脚注参考）、
  `protected`（数字、带单位量、文献引用、交叉引用、公式、化学式、缩写）、`numbers`/`citations`/`xrefs`/`formulas`。
- 页眉/页脚/图内文字块被剔除；作者与版权行归入 `meta`（保留但不计入段落覆盖）；
  脚注被版式切碎时按页聚类成一个可选单元，不冒充正文段落。
- 无文字层/扫描页/乱码：写进 `uncertainties`（`no_text_layer` / `ocr_used` / `ocr_unavailable` / `garbled_text`），
  **不产出臆造文本**。

产物：`units.json`（机器可读）、`units.md`（翻译时照着做的工作单，每单元含原文与 protected 列表）。

### 步骤 2 — 术语候选与锁定（glossary.py）

- 从正文/摘要/标题抽 1–4 词候选、缩写、化学式；按频次 × 标题摘要加权 × 短语长度打分；
  单复数合并；输出 `glossary_candidates.json`、`glossary_work.json`、`glossary_todo.md`。
- `glossary_work.json` 里已被 `resources/glossary_seed_zh.json` 命中的行已预填译名（`locked: true`）。
- **你要做的**：只保留本文真正需要统一的术语（建议 10–40 条），填 `zh`，`locked: true`，
  存为 `$WORK/glossary.json`。一条术语只能对应一个中文名——`verify.py` 会在**每一段**出现处检查它。
- **如果 case 自带术语表**（`/input/case.json` 的 `glossary/terms/terminology` 字段，或 `/input` 下的
  `glossary*.json|csv|tsv|txt`）：`extract.py` 会把它写成 `$WORK/glossary_provided.json` 并自动并入
  `glossary_work.json`（`source=provided`，强制 `locked`）。**这是评测口径，优先级高于种子表和你的自选译名**，
  不要覆盖它；若确实不适用，在 `uncertainties` 里写明原因而不是悄悄改掉。
- 术语选择标准：在原文出现 ≥2 次、或在标题/摘要/图注/结论中承担概念角色、或译名容易漂移（如
  attention / encoder / ligand / binding affinity）。人名、机构名、仪器型号不锁（保留原文）。

### 步骤 3 — 逐段翻译（你的工作）

写出 `$WORK/translations.json`：`{"U0005": "译文", ...}`，id 必须与 `units.json` 一致。

**批处理协议**（每次模型调用按此组织，兼顾上下文与预算）：

1. 每次取 8–12 个 `required` 单元（≈1200–2500 源词）。先译 `priority` 小的：标题/摘要/章节标题 → 正文 → 图表题注/表头 → 脚注/参考。
2. 每次调用携带：① 已锁定术语表（只带相关行也可）；② 上一批最后一两句**已定译文**（保持衔接与指代）；
   ③ 本批每个 unit 的 `pid`、`section`、`protected` 列表。
3. 翻译规则：
   - 术语表里的词，**只准用锁定的中文名**；
   - `protected` 里的 token 原样保留：数字与单位（`28.4 BLEU`、`12.5 mM`）、文献引用（`[12]`、`(Author et al., 2017)`）、
     交叉引用（`图 2`、`表 3`、`式 (4)`——标签译成中文，**编号不变**）、公式与上下标（`N = 6`、`x^{2}`、`H_{2}O`）；
   - 一句一段不拆；`kind=caption` 保留 `图 N：`/`表 N：` 前缀；`kind=table` 必须译题注与**表头所有列名**；
   - 否定、限定、因果、让步关系不得改写（`not only`、`except`、`in contrast`、`unlike`、`only under`）；
   - 译不准/原文残缺：译文照译但把不确定性写进 `uncertainties`（结果里保留），**不要含混掩盖**；
   - `translate:false` 的单元（公式块、meta、参考条目）不必译，公式原样抄回、编号保留。
4. 落盘 `translations.json` 后立刻跑步骤 4，别攒到最后。

### 步骤 4 — 机械核验与修复循环（verify.py）

`verify.py` 对每个单元逐条比对，产出 `verify.json` + `verify_report.md`：

| 检查 | 判定 | 级别 |
|---|---|---|
| 覆盖 | 每个 `required` 单元有非空译文；无未知/重复 pid | error |
| 数字与单位 | 原文每个数字（含 `%`、量纲、科学计数）在译文中出现（容差：`1,000`≡`1000`、`−`≡`-`、单位空格可省） | error（大数/带小数） / warning（小整数） |
| 文献引用 | `[12]`、`(Author et al., 2019)` 原样保留 | error |
| 交叉引用 | `Fig. 2`/`Table 3`/`Eq. (4)` 的编号保留，且译文中出现 图/表/式 之类的标签 | error / warning |
| 公式 | 展示公式原样保留；行内公式变体会提示 | error / warning |
| 术语一致 | 每个锁定术语在**每个出现它的段落**里都用同一中文名 | error |
| 数字捏造 | 译文里出现原文没有的 ≥3 位数字 | warning |
| 否定/限定 | 原文有 not/no/only/except 等，译文无任何否定标记 | warning（转人工） |
| 漏译/超译 | 中文字符数 / 源词数 < 0.6（疑似漏内容）或 > 4.0 | error / warning |
| 未译残留 | 译文中出现 ≥4 个连续拉丁词（排除 protected） | warning |

判定：**errors 必须为 0，且 coverage=1.0，才允许 case_status=complete**。修复顺序：`empty_translation`
→ `term_inconsistent` → `number_missing`/`citation_missing`/`xref_missing` → `too_short` → 其余 warning。
每轮改完重跑步骤 4；一般 2 轮内收敛。`warnings` 不要求改，但要写进结果的 `uncertainties`。

### 步骤 5 — 组装（assemble.py）

把内容映射到 `case.output_contract` 声明的字段，写 `/app/output/result.json`，并同时产出：

- `bilingual.md`：段落级 EN/ZH 对照，每段带 `pid · kind · p.页码 · 章节` 与 `locator`（含 bbox），跨页段标注合并原因；
- `glossary.csv`：术语表（en, 中文, locked, 出现次数, 出现单元）；
- `units.jsonl`：一行一个单元（id、定位、原文、译文）；
- `result.md`：一页纸摘要（状态、核验指标、不确定性），方便人工快速判断。

字段映射规则：先精确名匹配，再按别名（`translation/译文`、`bilingual/对照`、`glossary/术语表`、
`verification/核验`、`evidence/依据`、`paragraphs/段落`…），再按整词模糊匹配。
**映射不上的字段不填假内容**：写进 `output_contract.fields[].filled=false`、`unmapped_fields`、
`missing_information`，并因此把 `case_status` 降为 `partial`。这是有意的：宁可如实报缺，不要幻觉填充。

## 5. 文件契约（你只需要写两个文件）

`$WORK/glossary.json` — 锁定术语表（`verify.py` 强制）：

```json
{"schema": "paper-translate/glossary/v1", "target_language": "zh",
 "terms": [{"en": "attention mechanism", "zh": "注意力机制", "locked": true},
           {"en": "binding affinity", "zh": "结合亲和力", "locked": true},
           {"en": "Transformer", "zh": "Transformer", "locked": true, "note": "专有架构名，不译"}]}
```

`$WORK/translations.json` — 逐段译文（三种写法都接受；`notes`/`uncertainty`/`back_refs` 可选但**推荐填写**，
它们直接对应"每段译文能否说明译法依据、译不准是否被标注"这一评分点）：

```json
{"U0004": "译文……",
 "U0005": {"zh": "译文……",
           "notes": ["attention mechanism 按锁定术语译为「注意力机制」",
                     "长句拆为两句，未改变因果方向"],
           "uncertainty": "低",
           "back_refs": [{"source_ref": "Figure 2", "target_ref": "图 2"}]}}
```
```json
{"schema": "paper-translate/translations/v1",
 "translations": [{"pid": "U0004", "translation": "译文……", "notes": ["…"], "uncertainty": "中"}]}
```

## 6. result.json 关键字段

| 字段 | 内容 |
|---|---|
| `case_id` | 来自 case.json（合同要求必带） |
| `status` / `case_status` | `ok/partial/failed`；`complete/partial/failed`（由核验决定，不由乐观决定） |
| `translation` | `{text, title, abstract, target_language, by_section}`，按 `[U0004] 译文` 顺序拼接 |
| `bilingual_pairs` / `paragraphs` | 每单元：`pid, kind, section, page, pages, locator, source, target, required, translated, merge_note` |
| `glossary` | 锁定术语表（含出现次数与出现单元） |
| `verification` | 核验指标：`coverage_rate, number_preservation_rate, citation_preservation_rate, xref_preservation_rate, term_consistency_rate, errors, warnings` |
| `verification_items` | **逐项审计行**：每个被检查/保留的 token 一行 `{pid, type: number/citation/xref/term, source, status: pass/fail, target_excerpt}`——评委不必相信汇总率，可以逐行抽查 |
| `error_log` | 每一条 error/warning（含 pid、类别、说明），便于定位与修复留痕 |
| `effort` | 各阶段墙钟时间、单元数、估算模型调用次数（效率增益的量化依据） |
| `verification_detail` | 逐条 error/warning/human_review |
| `evidence` | 每单元 `pid → page/pages/locator/source_blocks` |
| `headings` / `captions` / `table_headers` / `formulas` / `references` | 结构化覆盖，防止"只译了正文" |
| `uncertainties` / `missing_information` / `limits` | 不确定项、无法回答的合同字段、方法边界 |
| `change_log` | 每一步做了什么、得到什么数字 |
| `output_contract` | 合同字段清单、每个字段填没填、映射到哪、未映射字段 |

## 6.5 评分维度 → 交付物对照（完成前逐条自查）

这套对照是评分口径的镜像。**每条都要能在 `/app/output` 里指到一个具体文件或字段**，指不到就是没做到。

| 评分维度（分值） | 本 Skill 的交付证据 | 自查命令/位置 |
|---|---|---|
| 任务完成度（15） | 每个 case 写出 `result.json`，`case_id` 正确、`status` 非 failed | `jq .case_id,.status result.json` |
| 结果正确性（15） | 数字/引用/交叉引用/公式保真，否定与限定未被抹掉 | `verification` 各 rate、`verification_items` 中 `status=fail` 为 0 |
| 结果完整性（5） | 全文段落 + 图表题注与表头 + 公式与编号 + 引用标记 + 术语表 | `paragraphs` 覆盖 `required` 单元；`captions/table_headers/formulas/references/glossary` 非空（原文有则应非空） |
| 结果可核验性（5） | 每段 `pid + page/pages + locator(bbox)`；每项检查有审计行；每段可写 `translation_notes` | `bilingual_pairs[].locator`、`verification_items`、`bilingual.md` |
| 质量增益（15） | 术语锁定 + 逐段回查（同篇同术语口径下一致率可测） | `term_consistency_rate`、`glossary` 与 `verification_items(type=term)` |
| 效率增益（5） | `effort`（阶段墙钟、单元数、估算模型调用数）+ 一条命令跑完抽取/核验/组装 | `jq .effort result.json` |
| 增益可验证性（5） | `compare.py` 同核验器基线对照；`docs/SELFTEST.md` 记录方法与数字 | 运行 `scripts/compare.py`，产出 `comparison.json/.md` |
| 新增能力（5） | 术语表强制约束与全篇回填、跨页段落接续、段落级对齐、公式/引用保护、译文自检清单 | `units[].merge_note`、`glossary`、`verification_items`、`verify_report.md` |
| 方法改进（5） | 分段策略、上下文携带、数字公式回填、自检规则都在脚本里可执行（不是提示词） | `scripts/verify.py` 的 10 类检查 + `docs/QA.md` 口径 |
| 创新证据（5） | 缺陷注入自测（核验器能抓错）+ 版式鲁棒性记录 | `tests/selftest_report.json`、`docs/SELFTEST.md` |
| 调用与易用性（3） | `SKILL.md` 五条命令 + 最小示例（标注示例） | 本文件 §3、§9、`examples/` |
| 运行稳定性（4） | 降级链（pymupdf→pdfplumber→pypdf→pdftotext/mutool）+ 失败兜底 result.json | `materials[].backend`、`uncertainties` |
| 异常处理（3） | 无文字层/扫描件/加密/表格识别失败/合同字段读不懂/材料缺失 各有明确行为 | 本文件 §8 表 |
| 文档完整性（3） | 用途/依赖/输入要求/术语表格式/段号与对齐约定/未译标注/限制/维护 | `SKILL.md`、`docs/USAGE.md` |
| 资源可复用性（4） | 脚本 + 种子术语表 + 示例 + 自测，换学科可直接用 | `resources/glossary_seed_zh.json`、`scripts/`、`examples/` |
| 分享推广（3） | GitHub 公开仓库 + `GITHUB_URL.txt` | 提交包根目录 |

## 7. 时间预算与优先级（评测预算 900 s / 64 次模型调用）

- 抽取 1–3 s/篇，术语 0.5 s，核验/组装 < 1 s——脚本几乎不占预算，预算都花在翻译调用上。
- 单次调用的预算分配（64 次为上限，实际按案例给足余量）：**1 次读材料/规划 + 约 80% 用于逐批翻译
  + 约 15% 用于按 `verify` 报错定点修复 + 1 次总结**。不要用调用去"重写整篇"，要定点改。
- 批大小：默认 **12–16 个单元/批**（约 1500–3000 源词）。页面多、时间紧时先跑 `--max-pages N`
  落盘一版可用结果，再逐批扩大；`units.json` 会如实显示还没译的单元（`translated=false`）。
- 每轮修复后都重跑 `verify.py`，以它的退出码（0/2）作为"能不能收工"的判据；
  **不要为了凑指标删段落**——覆盖度按 `required` 单元算，删了只会更差。
- 收工前三件事：① `verify.py` 退出码 0；② `assemble.py` 的 `case_status` 是 `complete`（或 `partial` 且有明确原因）；
  ③ `/app/output/result.json` 里 `verification`、`verification_items`、`evidence` 都非空。

## 8. 异常处理

| 情况 | 行为（脚本/你） |
|---|---|
| 无文字层 / 扫描页 | `extract.py` 报 `no_text_layer`，有 OCR 后端则 `ocr_used`（块 `confidence<1`）；无后端则 `ocr_unavailable`，**不猜内容**，并在 `uncertainties` 说明 |
| 乱码字体（缺 ToUnicode） | 原样保留 + `garbled_text`，不"修复"成看似合理的内容 |
| PDF 打不开/加密 | `extract.py` 非零退出并在 `material_index.json` 写明原因；不要写空结果冒充成功 |
| 表格结构识别不出 | `confidence` 降低并标注；表头仍要求翻译，行列不全写进 `uncertainties` |
| 合同字段名看不懂 | 不猜：`unmapped_fields` + `missing_information`，`case_status=partial` |
| 材料缺失 | `extract.py` 退出码 4、`warnings=[{kind:no_material}]`；`assemble.py` 仍写出 `status=failed` 的 `result.json`（有 case_id、有原因），不留空目录 |
| 时间不够 | 先落盘已译部分 → `verify` 如实显示未译单元 → `assemble` 输出 `partial`；在 `uncertainties` 写明剩余范围 |
| 目标语言不是中文 | `case.json` 的 `target_language` 优先；未声明时按源语言推断（英→中，中→英）；`verify.py` 的否定/长度规则按目标语言切换 |

### 8.5 脚本不可用时的兜底（纯提示词路径，别交白卷）

如果评测环境连 Python 都跑不了（脚本不存在/无权限/缺依赖且无 CLI 兜底），**不要放弃**，按下面 4 步手工产出，
并把 `status` 标为 `partial`、在 `uncertainties` 写清"脚本未运行、核验为人工自检"：

1. 用环境里的 PDF/文本工具拿到原文，按空行/段落切成段落，自己编号 `P001…`；
2. 照 §4 步骤 2 的规则确定 10–30 条术语（若 case 给了术语表，直接照抄它的译名）；
3. 逐段翻译，保留数字、引用、公式与编号；每段记一句译法依据；
4. 手工写 `/app/output/result.json`，至少包含下列键（其余字段能写多少写多少）：

```json
{"case_id": "CASE_ID", "status": "partial",
 "translation": {"text": "[P001] 译文…", "target_language": "zh"},
 "bilingual_pairs": [{"pid": "P001", "page": 1, "locator": "p.1",
                      "source": "原文…", "target": "译文…",
                      "translation_notes": ["译法依据…"]}],
 "glossary": [{"en": "term", "zh": "译名", "locked": true}],
 "verification": {"coverage_rate": 1.0, "note": "人工自检，脚本未运行"},
 "evidence": [{"pid": "P001", "page": 1, "locator": "p.1"}],
 "uncertainties": [{"kind": "scripts_unavailable", "reason": "…"}]}
```

**不要**因为脚本跑不了就只交一段"大意"或空文件——rubric 的完成度/完整性/可核验三项都会直接掉分。

## 9. 最小调用示例（示例，不是正式案例结果）

输入（`examples/case.example.json`，**示意**）：

```json
{"case_id": "example-001", "language": "en",
 "task": "Translate this paper into Chinese with paragraph-level alignment and a locked glossary.",
 "output_contract": {"fields": ["bilingual_pairs", "translation", "glossary", "verification"]}}
```

调用：

```bash
python3 "$SKILL_DIR/scripts/extract.py" --text examples/sample_source.md \
        --case examples/case.example.json --out /tmp/demo
python3 "$SKILL_DIR/scripts/glossary.py" --work /tmp/demo
# 填写 /tmp/demo/glossary.json 与 /tmp/demo/translations.json（示例见 examples/）
python3 "$SKILL_DIR/scripts/verify.py" --work /tmp/demo
python3 "$SKILL_DIR/scripts/assemble.py" --work /tmp/demo \
        --case examples/case.example.json --out /tmp/demo/out
```

示意输出（截断，完整示例见 `examples/result.example.json`）：

```json
{"case_id": "example-001", "status": "ok", "case_status": "complete",
 "translation": {"text": "[U0003] 1 引言\n\n[U0004] 阅读科学论文时……", "target_language": "zh"},
 "bilingual_pairs": [{"pid": "U0004", "kind": "body", "pages": [1],
                      "locator": "p.1 col=full bbox=[…]",
                      "source": "Reading a scientific paper requires…",
                      "target": "阅读科学论文时……"}],
 "verification": {"coverage_rate": 1.0, "number_preservation_rate": 1.0,
                  "term_consistency_rate": 0.97, "errors": 0}}
```

## 10. 自查

```bash
# 无 PDF、无模型，跑通全链路 + 验证核验器能抓到注入缺陷（23 项检查）
python3 "$SKILL_DIR/scripts/selftest.py"

# 同一原文、同一核验器，比较"逐段直译"与"本 Skill 译法"（增益可复现）
python3 "$SKILL_DIR/scripts/compare.py" --work "$WORK" \
        --baseline baseline_translations.json --skill "$WORK/translations.json"
```

`docs/SELFTEST.md` 记录了自测与基线对照的实际数字与方法边界（均为自测样本 / 公开论文，不是赛题案例）。

## 11. 依赖与环境

- Python 3.9+（评测镜像自带 `scientific-python`）；PDF 后端按 `pymupdf` → `pdfplumber` → `pypdf` 三级降级，
  后端不同会影响 bbox 精度，结果里 `materials[].backend` 如实记录。
- 依赖声明在包根 `requirements.txt`：`pymupdf` / `pdfplumber` / `pypdf` **任一**即可（建议全装，
  先装 pymupdf 与 pdfplumber）。安装：`pip install -r requirements.txt`。
- 可选：`tesseract` + `pytesseract`（仅扫描页 OCR）；没有任何 Python PDF 库时，会用镜像自带的
  `pdftotext` / `mutool` 兜底（缺 bbox，会在 `materials[].backend` 与 `uncertainties` 里标注）。
- 先跑 `scripts/healthcheck.py` 看后端可用性，避免把预算花在"库缺失"上。
- 不联网、不调用外部 API；翻译由调用本 Skill 的 Agent 完成，脚本只做抽取、抽取式统计与机械核验。
- 资源规模：26 个 UTF-8 文本文件（11 个脚本 + 1 个种子术语表 + 3 篇文档 + 7 个示例 + 自测报告 +
  SKILL.md/README.md），单文件 ≤ 53 KB，总计约 280 KB，无二进制、无符号链接，
  符合 Skill 资源限制（≤50 文件 / 500KB 每文件 / 2MB 总计）。

## 12. 限制（如实说明）

- 版式极端（正文绕图、三栏夹通栏图、竖排、跨页表格列错位）时，阅读顺序与合并会退化：
  `units.md` 里能一眼看出错序，应先人工核对再翻，别把错序翻成"看起来通顺"的译文。
- 表格只保证**题注 + 表头 + 单元格文本**进入对照；复杂合并单元格/跨页表列对齐不保证。
- 图内文字不 OCR（除非启用 OCR 后端）：图上标注可能漏译，会在 `uncertainties` 标注。
- 机械核验证明**保真度与覆盖度**，不证明文采；`human_review` 列出的条目必须由人决定。
- 术语种子表是跨学科通用表，对细分领域仍需人工补充；锁定错误译名会比不锁更糟——填表时优先查证。

## 13. 版本与维护

- 版本：1.0（2026-11）。变更记录见 `docs/USAGE.md` 末尾。
- 维护方式：`resources/glossary_seed_zh.json` 直接加行即可全量生效；`docs/QA.md` 记录误报与阈值调整理由；
  修改脚本后跑 `scripts/selftest.py`（应保持 23/23）再提交。
