# USAGE — 操作手册

面向"第一次用这个 Skill 的人/Agent"：每一步跑什么、产出什么、看到什么数字该做什么。
假设 Skill 在 `/skills/weekly-skill`，输入在 `/input`，工作区 `/app/work`，输出 `/app/output`。

---

## 0. 先看一眼输入

```bash
ls /input
cat /input/case.json        # case_id / task / output_contract / language
head -40 /input/task.md
```

材料可能是 PDF，也可能已经给了文本。`case.json` 里若用相对路径指向材料（如 `reference/paper.pdf`），
`extract.py` 会自动找到；找不到时显式给 `--pdf` 或 `--text`。

合同怎么读：

- `output_contract.fields`：本次必须回答的字段清单（**只认这个**，不要按字段名猜语义）；
- `output_contract.required`：必填项；
- `language` / `target_language`：目标语言；未给时按源语言推断（英→中、中→英）。

## 1. 抽取

```bash
python3 "$SKILL_DIR/scripts/extract.py" --input /input --out /app/work
```

产出：`units.json`、`units.md`、`material_index.json`。

先读 `units.md` 头几段，确认三件事：① 段落顺序对（双栏没有左右交替）；② 跨页段落是否被合并
（`*required, merged*` 标记）；③ 有没有 `uncertainties`（无文字层/乱码/OCR）。

常见参数：`--max-pages 3`（先跑前 3 页落盘）、`--pdf PATH`、`--text PATH`。

## 2. 术语

```bash
python3 "$SKILL_DIR/scripts/glossary.py" --work /app/work
```

产出：`glossary_candidates.json`（完整候选与出现位置）、`glossary_work.json`（待填表）、
`glossary_todo.md`（人看的表格）。种子表命中的行已预填译名。

选题口径（建议 10–40 条）：

- 必须进表：原文 ≥2 次、或在标题/摘要/图注/结论里承担概念角色的名词短语与缩写；
- 不要进表：人名、机构、仪器型号、通用词（model、method、result 这类在中文里本来就不会漂移的）；
- 一条术语只对应一个中文名。**锁错的译名比不锁更糟**——不确定就查证或干脆不锁。

保存为 `/app/work/glossary.json`（格式见 SKILL.md 第 5 节）。

## 3. 翻译（批处理协议）

写出 `/app/work/translations.json`。推荐节奏：

| 批 | 内容 | 调用预算 |
|---|---|---|
| 1 | 标题 + 摘要 + 各级章节标题 | 1 次 |
| 2–N | 正文段落 8–12 单元/批（约 1200–2500 源词） | 每次 1 次 |
| N+1 | 图表题注 + 表头 | 1 次 |
| N+2 | 修复轮（按 verify 报的 pid 定点改） | 1–2 次 |
| N+3 | 脚注/参考文献（可选，时间够再做） | 1 次 |

每次调用携带：本批 `pid + section + protected`、锁定术语表（相关行）、上一批末尾一两句已定译文。
详见 SKILL.md 第 4 节步骤 3。

**先落盘再迭代**：第一批译完就写 `translations.json` 并跑第 4 步，不要等全文。

## 4. 核验与修复循环

```bash
python3 "$SKILL_DIR/scripts/verify.py" --work /app/work
```

看 `verify_report.md` 的四个数字：`coverage`、`number_preservation`、`term_consistency`、`errors`。
退出码 0 = 机械核验通过；2 = 需要修复。

修复优先级（修完重跑，通常 2 轮收敛）：

1. `empty_translation` / `missing` → 补译该段；
2. `term_inconsistent` → 把该段术语改成锁定译名（必要时改术语表，但要全篇一致）；
3. `number_missing` / `citation_missing` / `xref_missing` / `formula_changed` → 回原文补回原样 token；
4. `too_short` → 大概率漏了半句或把两段并成一句，回 `units.md` 对照；
5. `warnings`（`negation_unverified`、`number_not_in_source`、`untranslated_run`）→ 进 `uncertainties` 或改，
   不要求清零，但不许装作没看见。

## 5. 组装

```bash
python3 "$SKILL_DIR/scripts/assemble.py" --work /app/work --case /input/case.json --out /app/output
```

产出：`result.json`、`bilingual.md`、`glossary.csv`、`units.jsonl`、`result.md`。

检查 `result.json`：

- `case_status`：`complete` 只会在 coverage=1.0 且 errors=0 时出现；
- `output_contract.fields`：每个声明字段 `filled:true/false`，`unmapped_fields` 必须为空才算完整；
- `uncertainties` / `missing_information` / `limits`：是否如实写了；
- `verification`：四个率是否都在 1.0 附近。

## 6. 自查与增益度量

```bash
python3 "$SKILL_DIR/scripts/selftest.py"            # 21 项确定性检查（无需 PDF、无需模型）
python3 "$SKILL_DIR/scripts/compare.py" --work /app/work \
        --baseline baseline_translations.json --skill /app/work/translations.json
```

`compare.py` 用**同一核验器**打分两份译文，输出覆盖率/数字/引用/术语一致率的差值。要用自己的基线，
就按"逐段直译、不带术语表、不带保护 token"的方式译一遍，存成 JSON，再跑这条命令。

## 7. 时间不够怎么办

1. 先 `--max-pages` 或只译 priority 1–2 的单元，跑通 1→5 落盘；
2. `verify` 会显示未译单元 → `case_status=partial`，这是允许的、诚实的；
3. 在 `uncertainties` 写明"未覆盖范围 + 原因"；
4. 有余量再按 priority 补译并重跑 4→5。

## 8. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 1.0 | 2026-11 | 首版：段落单元抽取（跨页合并）、术语锁定、机械核验（10 类检查）、合同驱动组装、selftest/compare |
