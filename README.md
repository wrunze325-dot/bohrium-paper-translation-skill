# paper-translate — 术语锁定 + 段落对齐的科研论文翻译 Skill

给 Agent 用的文献翻译 Skill：把真实科研论文译成**可复核**的中英段落级双语对照。
它保证的不是文采，而是四件可以被机器检查的事：

1. **段落全** —— 双栏/跨页打断的段落合并回同一个单元，每个单元有稳定 id 与页码/bbox 定位；
2. **术语稳** —— 先从原文抽术语、锁定唯一中文名，再由核验器在**每一段**的出现处逐字回查；
3. **关系准** —— 数字、单位、公式、文献编号、交叉引用编号原样保留，改写/漏掉会被报出来；
4. **可核验** —— 每段译文指回原文页码与 bbox，核验报告给出保真率、错误清单和需要人工确认的条目。

> 适用：英文学术 PDF（单栏/双栏/多栏、跨页长文）→ 中文；也支持给出文本副本、或改为其他目标语言。
> 不适用：纯扫描件且无 OCR 后端（会如实报"无文字层"，不编造内容）。

## 快速开始

```bash
SKILL_DIR=/path/to/paper-translate     # 目录内含 SKILL.md
WORK=/app/work; OUT=/app/output; mkdir -p "$WORK" "$OUT"

python3 "$SKILL_DIR/scripts/extract.py" --input /input --out "$WORK"    # 段落单元 + 定位 + 保护 token
python3 "$SKILL_DIR/scripts/glossary.py" --work "$WORK"                 # 术语候选 + 待填表
# 填写 $WORK/glossary.json 与 $WORK/translations.json（格式见 SKILL.md 第 5 节）
python3 "$SKILL_DIR/scripts/verify.py"   --work "$WORK"                 # 机械核验，不过就改
python3 "$SKILL_DIR/scripts/assemble.py" --work "$WORK" --case /input/case.json --out "$OUT"
```

产出：`result.json`（按 case 的 `output_contract` 组装）、`bilingual.md`（段级 EN/ZH 对照）、
`glossary.csv`、`units.jsonl`、`result.md`。

## 目录

```
SKILL.md                        Skill 本体（Agent 读这个）
scripts/extract.py              PDF/文本 → 段落单元（阅读顺序、跨页合并、保护 token、定位）
scripts/pdf_outline.py          版面解析内核（pymupdf → pdfplumber → pypdf 三级降级）
scripts/po_tables.py            表格结构；po_formulas.py 公式；po_ocr.py 扫描页 OCR 探测
scripts/glossary.py             术语候选 / 种子词表预填 / 待填表
scripts/verify.py               10 类机械核验（覆盖/数字/引用/交叉引用/公式/术语/否定/长度/未译/结构）
scripts/assemble.py             合同驱动组装 result.json + 双语对照件 + 报告
scripts/compare.py              同一核验器下的基线 vs Skill 增益度量
scripts/selftest.py             确定性自测（无 PDF、无模型；含缺陷注入）
resources/glossary_seed_zh.json 148 条跨学科种子术语
docs/USAGE.md                   操作手册（批处理协议、修复循环、时间预算）
docs/QA.md                      每条核验规则的判据、级别与已知误报
docs/SELFTEST.md                自测与基线对照的实际数字 + 方法边界
examples/                       最小输入 / 调用 / 示例输出（明确标注为示例）
tests/selftest_report.json      最近一次自测的机器可读结果（23/23）
```

## 为什么不是"写个更好的提示词"

| 只写提示词 | 本 Skill |
|---|---|
| 模型每段重新决定译名 | 术语表先锁定，核验器逐段回查同一字符串 |
| 跨页段落被拆成两段/漏一段 | 版面感知合并 + 稳定 `pid` + 覆盖度检查 |
| 数字、引用、公式被"顺手改写" | 抽成 protected token，译文里必须原样出现 |
| 质量靠自觉 | `verify.py` 给出覆盖率 / 数字保真 / 引用保真 / 术语一致率与逐条错误 |
| 结论无法回溯 | 每段带 `page/pages/bbox/locator`，可回原文逐句核对 |

## 自测与增益（摘要，详见 `docs/SELFTEST.md`）

- `scripts/selftest.py`：**23/23** 通过。注入 4 类缺陷（删交叉引用编号、删数值、换术语、删整段），核验器全部抓到。
- 公开论文冒烟（arXiv 1706.03762 前 3 页，23 单元/21 必译）：覆盖率 1.000、数字 46/46、引用 20/20、
  交叉引用 3/3、术语一致 49/49、硬错误 0。
- 同原文同核验器的基线对照：覆盖率 61.9%→100%、数字保真 28.6%→100%、引用保真 0%→100%、
  交叉引用保真 50%→100%、硬错误 28→0。

> 以上均为**自测**，不是任何赛题固定案例的成绩；方法边界写在 `docs/SELFTEST.md` 第 3 节。

## 依赖

- Python 3.9+；`pymupdf`（首选）或 `pdfplumber` 或 `pypdf` 任一即可，缺失时自动降级并在结果里标注；
- 可选 OCR：`tesseract` + `pytesseract`（仅扫描页需要，失败会如实报告）；
- 不联网、不调用外部 API；翻译由调用 Skill 的 Agent 完成。

## 限制

- 极端版式（正文绕图、三栏夹通栏图、竖排）会退化：先看 `units.md` 的段落顺序再决定是否人工校正；
- 表格保证题注/表头/单元格文本进入对照，复杂合并单元格与跨页表列对齐不保证；
- 机械核验证明保真与覆盖，不证明文采；`human_review` 条目必须人工确认；
- 种子术语表是通用表，细分领域需自行补充（**锁错译名比不锁更糟**）。

## 许可与引用

本仓库为"玻尔产品周赛 · 阅读03｜文献翻译"参赛作品，可自由用于学术与研究用途。
示例中的自测样本（`examples/sample_source.md`）与公开论文（arXiv 1706.03762）仅用于演示与自测，
不包含任何赛题固定案例的答案。
