---
name: paper-translate
description: "把科研论文译成可逐段复核的中文双语对照，并完成基于论文的问答、证据提取、知识结构化；实际运行内嵌确定性程序检查真实材料、段落、术语、数字单位、公式、引用、否定关系与答案证据。用于文献翻译、论文翻译、长文分段、术语一致、bilingual translation、论文问答和证据定位；不用于只摘要、审稿或文学润色。"
---

# paper-translate — 五步翻译主流程 + 可执行确定性核验

**版本：v3.0-bestbase-r1。** 本文件同时包含 Agent 指令和内嵌 Python runtime。目标是完整的逐段翻译、双语对照与可回查答案，不是大意改写。程序通过不等于语义正确；任何审计错误、范围未证实、合同降级或关系漏审都不得写成 `success/complete`。

## 1. 输入、输出与硬约束

1. 先读 `/input/case.json`、`/input/task.md`（若实际位于 `/input` 根目录则读该处）和实际材料；记录非空 `case_id`、原 `task`、`output_contract`、目标语言和输入问题列表。不得从文件名或领域标签补造内容。
2. 中间文件写入 `/app/work`，最终结果写入 `/app/output/result.json`。正常与应急结果均带 `skill_version:"v3.0-bestbase-r1"`、原合同字段、状态、证据、不确定性、缺失信息与变更记录。
3. 启动即写合法 partial checkpoint 和合同字段为 `null` 的诚实 `result.json`，之后原子更新；材料缺失/损坏且无可交付内容为 `failed`，已处理一部分为 `partial`，不得交空目录或裸 traceback。
4. 每个非空内容单元有唯一 `pid`、原文、`kind`、真实 `locator`。`title/abstract/heading/body/caption/table/footnote` 均必译，禁止 `translate:false`；除 `meta` 外禁止 `required:false`。公式和参考文献可原样回填，正文、结果、图注和脚注不可省略。
5. 预算为 **900 秒、64 次模型请求、单次回复含推理最多 16384 tokens**。关系复核与 notes 随翻译同批生成，不得一段或一个触发词一次请求。

## 2. 五步主流程（严格按顺序）

### 第 1 步：真实材料转文本、恢复版面并建立 units

先用 `ls -R /input` 或等价只读列举定位材料。PDF 使用环境已有的 `pdftotext -layout`、PyMuPDF 或其他实际可用提取器；扫描件只在确有 OCR 时识别，否则标限制。恢复双栏阅读顺序，跨页/跨栏续段合并但保留全部物理页；标题、摘要、章节、正文、图注、表格、公式、脚注、参考文献分别成单元。

**材料真实性是完成门槛。** `/app/work/units.json` 是机器真源，`/app/work/units.md` 只是它的同步可读投影，二者必须来自同一结构化数据并在每批增量更新。只有 MD 时必须报可修复的 `units_md_adapter_required`，不得把 MD 当作 runtime 输入。runtime 会从 JSON 生成/校验投影；不要手工维护两套不同事实。

每个声明材料写 `material_id/path`；runtime 实际打开路径、计算 **SHA256**、运行提取器并绑定物理页数。多材料的 unit/block/evidence 必须带 `material_id`，页码是该材料内的本地页码，不得把两个单页 PDF 当成全局第 1、2 页。纯文本使用空 `pages` 与真实行号/块号 locator。`page` 必须等于 `pages[0]`，locator 中明确的 `p.N` 必须与 `pages` 完全一致。

`raw_source_text` 与 `source_blocks.json` 至少一种覆盖实际提取全文，不需要重复保存两套。无 blocks 时，所有 unit 原文按顺序规范化后必须等于 raw，且 raw 必须等于实际材料提取文本；有 blocks 时，纳入块与 units 对账，纳入/排除块按顺序覆盖实际全文。一个非 meta PID 只能归属一个纳入块。

排除块只能是可审计的空白页或短重复页眉/页脚，必须有材料、当地页码、原文片段和具体理由；`skip`、任意正文/结果/图注/脚注排除均失败。示意结构（仅为接口示例）：

```json
{"materials":[{"material_id":"M1","path":"/input/paper.pdf"}],
 "units":[{"pid":"P001","material_id":"M1","kind":"body","page":1,"pages":[1],
 "locator":"p.1 bbox=[10,60,300,120]","source":"The complete source paragraph.",
 "source_block_ids":["B001"]}]}
```

### 第 2 步：建立并锁定术语表

通读全文提取约 10–40 条承担概念角色、重复出现或容易漂移的术语。若输入提供 `glossary/terms/terminology` 或 `glossary*.json|csv|tsv|txt`，其译名优先且不得擅改。一条原文术语只锁定一个目标译名；人名、机构、仪器型号、架构专名可用 `en==zh` 锁定保留。写入 `/app/work/glossary.json`：

```json
{"terms":[{"en":"attention mechanism","zh":"注意力机制","locked":true},
          {"en":"Transformer","zh":"Transformer","locked":true,"note":"专名不译"}]}
```

非法 JSON/条目不得当成空表。术语按每段实际出现次数核验，同一术语不能在标题、摘要、正文、图注和结论中换名。

### 第 3 步：8–12 段自适应 token 分批翻译并逐批落盘

按 `pid` 顺序，每批 **8–12 段**，通常约 1200–2500 源词；根据源文、译文、notes、关系记录和推理的总 token 自适应缩量。公式/表格密集或长句批次降到约 **800–1500 源词**，不得逼近 16384-token 单次回复上限。每批携带锁定术语表和上一批最后 1–2 句已定译文，不另起逐段请求。

七条保留规则写死：术语唯一；数字及其多重集合不变；数值与单位绑定且不得错误换算；数值/作者—年份引用保留；`Fig./Table/Eq./Section/Appendix` 编号和类型保留；公式不多不少；否定、限定、条件、因果、让步及段落边界不变。单位翻译允许等价形式，如 `5 ms → 5 毫秒`，但 `ms→秒、Pa→V、W→J` 必须拦截。不要把冠词 `A` 或“聚焦/天然”等汉字子串当单位。

每批同时写：

- `translations.json`：最终译文、`notes`、`uncertainty`、`back_refs`；notes 只能是非空字符串或非空字符串数组，无特殊处理填“按原文语序直译，无术语或结构调整”；
- `relation_reviews.json`：本批每个否定/限定/条件/因果/让步 occurrence 一条具体记录；
- 当前 `units.json` 与同步 `units.md`、checkpoint 和原子 partial result。每批结束立即提取并运行第 5 步的 runtime，而非等全文结束。

关系记录中的 `source_span/target_span` 必须是该 PID 的真实非空子串，`reviewed:true`、`verdict:"pass"`。按 **source occurrence 唯一定位**：优先给 `source_start/source_end`，重复精确 span 也可给零基 `source_occurrence`；一条记录只覆盖一个触发 occurrence，并对应一个目标子句。不能用一个 `not` 清除两个否定。否定目标可为“不/未/没有/并未/缺乏/缺少/未能”等等价表达，但 Agent 仍须核对对象、谓词、条件与辖域；`No. 2 → 2号` 不是否定。

### 第 4 步：逐段核验与局部修复（最多两轮）

把结果写 `/app/work/verify.md`，并实际查看 runtime 的 `verification_items/error_log`。以下任一失败都阻塞 complete：覆盖/PID、真实材料范围、页码定位、数字/单位/比较符、公式、引用、交叉引用、术语次数、目标语言、过短译文、notes、逐 occurrence 关系复核、问答/提取证据和合同类型。

- 所有实际翻译的短标题、长标题、摘要、章节、正文、图注、表格、脚注都检查目标语言；只有锁定的 `en==zh` 专名可完整保留。公式和参考文献回填豁免。
- **只修改报错 PID 的那句/那段**，不全文重写；修完重跑。关系与 notes 已在第 3 步随批生成，不新增逐关系调用。
- 无检查项的 preservation/review rate 为 `null`。机械检查不能证明指代、因果或答案语义正确，最终 Agent 仍须逐项对照源/目标子句和 quote。

### 第 5 步：逐题问答、组装合同并实际运行 runtime

若任务/合同要求问答或提取，另写 `answers.json`/`extraction.json`。普通答案和 `not_reported` 均可用非空 `evidence[]`，runtime 逐项检查 `pid/locator/quote`；也兼容单条顶层证据。quote 必须是对应 unit 原文子串，locator 必须完全一致。`not_reported` 另需具体非空 `search_scope` 和 `uncertainty`，不得编造未报告结论。

按输入 `questions/question_list` 建立 `question_id`；任务中明确的 `Q1/Q2` 也构成问题列表。每题恰好一个答案、证据和状态，缺题、重题、未知 ID 不得 complete。extraction 除证据元数据外至少一个非空业务字段。

合同映射先精确名，再使用两版别名并集：`translation/译文`，`bilingual_pairs/bilingual/对照/段落/双语对照`，`glossary/术语表`，`verification/核验/核验指标`，`evidence/依据`，`answer/问答` 等。`fields/properties/required` 的声明取并集并合并同名 property spec；如合同声明 `translation.type=string`，最终必须是真正字符串。未知字段写 `null + missing_information + partial`，禁止模糊猜字段。

从当前已安装 SKILL **重新 `rindex` 提取、编译并实际运行**（不可使用其他目录的旧副本）：

```bash
python3 - <<'PY'
from pathlib import Path
import py_compile
skill = Path('/skills/weekly-skill/SKILL.md').read_text(encoding='utf-8')
start = skill.rindex('# BEGIN PAPER_TRANSLATE_RUNTIME')
end = skill.index('# END PAPER_TRANSLATE_RUNTIME', start)
out = Path('/app/work/paper_translate_runtime.py')
out.write_text(skill[start:end], encoding='utf-8')
py_compile.compile(str(out), doraise=True)
PY
python3 /app/work/paper_translate_runtime.py \
  --work /app/work --case /input/case.json --out /app/output
```

程序退出码 0 只表示已尽力写结果。必须查看 `case_status/status/run_status`、`verification.errors`、`source_scope.materials`（实际路径、SHA256、提取器、物理页数）、`output_contract.unmapped_fields` 和 checkpoint。同步产出 `bilingual.md/glossary.csv/result.md`。最终只有覆盖率 1、错误 0、审计全过、材料真实、逐题完整、合同类型符合时才为 `success/complete`。

## 3. 900 秒 / 64 请求的强制分配

- **0–120 秒**：材料清单、units JSON/MD、partial checkpoint 和首批；不得先长时间规划而不落盘。
- **120–620 秒**：顺序翻译，最多 **40–44 次**请求；关系与 notes 随批生成，QA/提取合并且最多 **6 次**。
- **620–820 秒**：定点修复最多 **8 次**；始终保留至少 **4 请求和 60–80 秒**做最终 runtime、合同及状态检查。
- 到 **700 秒或 52 请求**停止开新批，优先保证已处理范围证据完整并诚实 partial。任何时刻原子更新 result。
- 第 1、2、4、5 步的文件操作和程序核验不冒充模型请求；runtime 的 `effort` 只报告 `assembler_runtime_seconds`，不冒充全流程耗时。

## 4. 异常处理表

| 情况 | 必须行为 |
|---|---|
| 无文字层/扫描模糊 | 有真实 OCR 才识别并记来源/置信度；否则 failed 或具体 partial，不猜字 |
| 公式/表格为图片 | 标位置和 `[公式/表格为图片，未翻译]`，其余正文照译 |
| 参考文献解析失败 | 保留原格式与引用标记，只译可见说明文字 |
| 原文残缺/混杂 | 照译可见部分，在 uncertainties 写 PID、范围、原因 |
| 材料路径不存在/哈希或页数不符 | 不得 complete；保留实际错误，不用自报 raw 绕过 |
| 正文/results/caption/footnote 被排除 | 拒绝排除并修复，不得缩小声称范围 |
| 合同未知或类型不合 | `null + missing_information + partial`，不编值 |
| 畸形 JSON/PID/review/unit_pids | 转为具体验证错误，合法 JSON 应急结果，不输出裸 traceback |
| Python 不可用 | 手工保留同样的诚实结果并降 partial，注明“内嵌程序未运行” |
| 超长/预算将尽 | 停止新批，保存已完成范围、missing_pids/next_pid 和具体限制 |

## 5. 最小接口示例与边界

合成示例（不是正式案例答案）：源句 `The attention mechanism achieves 28.4 BLEU [12].`，锁定 `attention mechanism → 注意力机制`，译为 `该注意力机制取得了 28.4 BLEU [12]。`，notes 写“采用锁定术语；数值与引用原样保留”，并提供真实 unit locator/quote。此例仅演示接口。

已知边界：复杂合并单元格、正文绕图、竖排、低质量 OCR 和图内文字可能需要人工接管；runtime 证明声明范围覆盖、真实材料绑定和标记保真，不证明完整语义等价。是否实际执行 runtime 仍须由 Agent trace 证明；仅直接运行 Python 的本地回归不等于真实 Agent 端到端验证。

## 6. 内嵌确定性 runtime

```python
# BEGIN PAPER_TRANSLATE_RUNTIME
import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from collections import Counter, defaultdict

SKILL_VERSION = 'v3.0-bestbase-r1'
CONTENT_KINDS = {'title', 'abstract', 'heading', 'body', 'caption', 'table', 'footnote'}
ALL_KINDS = CONTENT_KINDS | {'formula', 'reference', 'meta'}
BACKFILL_KINDS = {'formula', 'reference'}
CJK = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
NUMBER = re.compile(r'(?<![\w])[-+−]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?%?')
CITATION_BRACKET = re.compile(r'[\[［]\s*\d+(?:\s*(?:[,，;；]|[-–—])\s*\d+)*\s*[\]］]')
AUTHOR = r'[A-Z][A-Za-zÀ-ÖØ-öø-ÿ\-]+'
# Author names are case-sensitive; only the et al. marker is matched case-insensitively.
CITATION_AUTHOR = re.compile(
    rf'\b{AUTHOR}(?:\s+et\s+al\.?|\s*等|\s+(?:and|&)\s+{AUTHOR}|\s*(?:和|与)\s*{AUTHOR})?\s*(?:\(\d{{4}}\)|,\s*\d{{4}})')
XREF_ID = r'(?:(?:S|A)?\d+(?:\.\d+)*[A-Za-z]?|[A-Za-z])'
XREF_SEP = r'(?:,|，|、|and|&|和|与|through|to|[-–—])'
XREF_EN = re.compile(
    rf'\b(Fig(?:ure)?s?|Tables?|Eq(?:uation)?s?|Sections?|Appendix|Appendices)\.?\s*'
    rf'\(?\s*({XREF_ID}(?:\s*{XREF_SEP}\s*{XREF_ID})*)\s*\)?', re.I)
XREF_ZH = re.compile(
    rf'(图|表|式|方程|公式|章节|节|附录)\s*\(?\s*'
    rf'({XREF_ID}(?:\s*{XREF_SEP}\s*{XREF_ID})*)\s*\)?', re.I)
XREF_ZH_POST = re.compile(rf'第\s*({XREF_ID})\s*(节|章)', re.I)
FORMULA = re.compile(
    r'(?<![\w])((?:\\[A-Za-z]+|[A-Za-z])[A-Za-z0-9_^{}\\]*'
    r'(?:\s*[-+*/^]\s*(?:\\[A-Za-z]+|[A-Za-z0-9_^{}]+))*'
    r'\s*=\s*(?:\\[A-Za-z]+|[A-Za-z0-9_^{}.]+)'
    r'(?:\s*[-+*/^]\s*(?:\\[A-Za-z]+|[A-Za-z0-9_^{}]+))*)')
COMPARISON = re.compile(r'<=|>=|≤|≥|≠|≈|<|>|=')
# Units are recognized only when attached to a numeric/quantity phrase.  This avoids
# treating the article "A" or Chinese substrings such as 聚焦/天然 as units.
UNIT_TOKEN = (
    r'mg/kg|ug/kg|µg/kg|μg/kg|毫秒级|毫秒|帕斯卡|伏特|安培|瓦特|焦耳|牛顿|开尔文|'
    r'摄氏度|千克|公斤|毫克|微克|毫升|微升|千米|公里|厘米|毫米|纳米|赫兹|分钟|小时|'
    r'mM|µM|μM|uM|ms|us|µs|μs|ns|kg|mg|ug|µg|μg|ng|mL|µL|μL|uL|'
    r'kHz|MHz|GHz|Hz|km|cm|mm|nm|Pa|mol|molar|min|days?|'
    r'h|s|g|L|m|K|V|A|W|J|N|°C|℃|%|％|帕|伏|安|瓦|焦|牛|开|秒|米|克|升|天|日'
)
QUANTITY_PREFIX = (
    r'(?<![\w])[-+−]?(?:\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?|'
    r'one|two|three|four|five|six|seven|eight|nine|ten|several|few|many|'
    r'[零一二两三四五六七八九十百千万数多几]+)\s*'
)
QUANTIFIED_UNIT = re.compile(rf'{QUANTITY_PREFIX}({UNIT_TOKEN})(?![A-Za-z0-9_])', re.I)
METRIC_UNIT = re.compile(r'(?<![A-Za-z0-9_])(BLEU|ROUGE|F1)(?![A-Za-z0-9_])')
NEGATION_TARGET = re.compile(
    r"(?:不|未|没|无|非|莫|勿|否|毫无|绝不|缺乏|缺少|未能|\b(?:not|no|never|none|neither|nor|cannot|without|"
    r"fail(?:s|ed)?|lack(?:s|ing)?)\b|\b[A-Za-z]+n['’]t\b)", re.I)
ENGLISH_RUN = re.compile(r'\b[A-Za-z]+(?:\s+[A-Za-z]+){5,}\b')
RELATION_PATTERNS = [
    ('negation', re.compile(r"\b(?:not|no|never|none|neither|nor|cannot|without|fail(?:s|ed)?|lack(?:s|ing)?|[A-Za-z]+n['’]t)\b", re.I)),
    ('restriction', re.compile(r'\b(?:only|unless|except|rather\s+than|instead\s+of|at\s+most|at\s+least|up\s+to)\b', re.I)),
    ('conditional', re.compile(r'\b(?:if|provided\s+that|providing\s+that)\b', re.I)),
    ('causal', re.compile(r'\b(?:because|therefore|thus|due\s+to|cause(?:s|d)?|lead(?:s)?\s+to)\b', re.I)),
    ('concession', re.compile(r'\b(?:although|though|however|but|despite|whereas)\b', re.I)),
]
FATAL_KINDS = {
    'case_missing', 'case_invalid_json', 'case_invalid_type', 'case_id_missing',
    'units_missing', 'units_invalid_json', 'units_invalid_type', 'units_empty',
    'translations_missing', 'translations_invalid_json', 'translations_invalid_type',
}
ALIASES = {
    'translation': {'translation', 'translated_text', 'target_text', 'translation_text', '译文'},
    'bilingual_pairs': {'bilingual_pairs', 'bilingual_paragraphs', 'bilingual', 'paragraphs', 'alignment', 'segments', '双语对照', '对照', '段落'},
    'glossary': {'glossary', 'terms', 'terminology', 'term_table', '术语表'},
    'verification': {'verification', 'stats', 'metrics', 'quality_metrics', '核验指标', '核验'},
    'verification_report': {'verification_report', 'checks', 'audit', 'self_check', '核验报告'},
    'terminology_consistency': {'terminology_consistency', 'terminology_consistency_check', 'term_consistency'},
    'evidence': {'evidence', 'sources', 'locators', 'anchors', '依据', '来源'},
    'uncertainties': {'uncertainties', 'limitations', 'caveats', '不确定性'},
    'answer': {'answer', 'answers', 'qa', 'qa_report', '问答'},
    'extraction': {'extraction', 'extracted', 'knowledge', 'knowledge_structure', '提取结果'},
    'summary': {'summary', 'run_summary'},
    'status': {'status', 'run_status'},
    'case_status': {'case_status'},
    'case_id': {'case_id'},
    'task': {'task'},
}
ALIASES = {key: {x.lower() for x in values} for key, values in ALIASES.items()}


def atomic_dump(path, obj):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    temporary = os.path.join(directory, '.' + os.path.basename(path) + f'.{os.getpid()}.tmp')
    with open(temporary, 'w', encoding='utf-8') as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=1, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def read_json(path):
    if not os.path.exists(path):
        return None, 'missing'
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle), None
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return None, 'invalid'


def as_notes(value, issue=None, pid=None):
    if isinstance(value, str):
        if value.strip():
            return [value.strip()]
    elif isinstance(value, list):
        valid = bool(value) and all(isinstance(item, str) and item.strip() for item in value)
        if valid:
            return [item.strip() for item in value]
    if value is not None and issue is not None:
        issue('error', 'translation_notes_invalid', pid,
              'notes must be a non-empty string or a non-empty array containing only non-empty strings')
    return []


def normalize_scope(text):
    text = unicodedata.normalize('NFKC', text or '')
    text = text.replace('\u00ad', '')
    return re.sub(r'\s+', '', text)


def number_norm(text):
    return unicodedata.normalize('NFKC', text).replace(',', '').replace('−', '-').replace(' ', '').lower()


def unit_norm(text):
    value = unicodedata.normalize('NFKC', text).replace('μ', 'µ').replace('％', '%')
    aliases = {
        'ug': 'µg', 'uM': 'µM', 'us': 'µs', 'uL': 'µL', 'ug/kg': 'µg/kg',
        '毫秒': 'ms', '毫秒级': 'ms', '秒': 's', '分钟': 'min', '小时': 'h',
        '米': 'm', '千米': 'km', '公里': 'km', '厘米': 'cm', '毫米': 'mm', '纳米': 'nm',
        '千克': 'kg', '公斤': 'kg', '毫克': 'mg', '微克': 'µg', '克': 'g',
        '升': 'L', '毫升': 'mL', '微升': 'µL', '帕': 'Pa', '帕斯卡': 'Pa',
        '伏': 'V', '伏特': 'V', '安': 'A', '安培': 'A', '瓦': 'W', '瓦特': 'W',
        '焦': 'J', '焦耳': 'J', '牛': 'N', '牛顿': 'N', '开': 'K', '开尔文': 'K',
        '摄氏度': '°C', '赫兹': 'Hz', '天': 'day', '日': 'day', 'day': 'day', 'days': 'day',
    }
    return aliases.get(value, value)


def find_units(text):
    """Return canonical units only from numeric/quantity contexts."""
    values = [unit_norm(match.group(1)) for match in QUANTIFIED_UNIT.finditer(text)]
    values.extend(unit_norm(match.group(1)) for match in METRIC_UNIT.finditer(text))
    return values


def comparison_norm(text):
    return {'≤': '<=', '≥': '>=', '=<': '<=', '=>': '>='}.get(text, text)


def formula_norm(text):
    value = unicodedata.normalize('NFKC', text or '')
    value = value.replace('−', '-').replace('×', '*').replace('·', '*')
    value = re.sub(r'\\(?:left|right|!|,|;)\s*', '', value)
    value = value.replace('\\(', '').replace('\\)', '').replace('\\[', '').replace('\\]', '')
    return re.sub(r'[\s$]', '', value).rstrip('.,;').lower()


def mask_spans(text, spans):
    chars = list(text)
    for start, end in spans:
        for index in range(start, min(end, len(chars))):
            chars[index] = ' '
    return ''.join(chars)


def citation_spans(text):
    return [m.span() for m in CITATION_BRACKET.finditer(text)] + [
        m.span() for m in CITATION_AUTHOR.finditer(text)]


def citation_bracket_norm(text):
    value = unicodedata.normalize('NFKC', text)
    value = value.replace('，', ',').replace('；', ',').replace(';', ',').replace('–', '-').replace('—', '-')
    return re.sub(r'\s+', '', value)


def author_citation_present(raw, target):
    match = re.search(r'\((\d{4})\)|,\s*(\d{4})$', raw)
    if not match:
        return False
    year = match.group(1) or match.group(2)
    normalized_target = unicodedata.normalize('NFKC', target)
    if not re.search(rf'(?<!\d){year}(?!\d)', normalized_target):
        return False
    head = raw[:match.start()].strip().rstrip(',').strip()
    et_al = bool(re.search(r'\bet\s+al\.?', head, re.I))
    if et_al:
        if not (re.search(r'\bet\s+al\.?', normalized_target, re.I) or '等' in normalized_target):
            return False
        head = re.sub(r'\s+et\s+al\.?', '', head, flags=re.I)
    names = re.findall(AUTHOR, head)
    ignore = {'and', 'et', 'al'}
    names = [name for name in names if name.lower() not in ignore]
    return bool(names) and all(re.search(rf'(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])',
                                         normalized_target, re.I) for name in names)


def xref_kind(label):
    value = label.lower()
    if value.startswith('fig') or label == '图':
        return 'figure'
    if value.startswith('table') or label == '表':
        return 'table'
    if value.startswith('eq') or label in {'式', '方程', '公式'}:
        return 'equation'
    if value.startswith('section') or label in {'节', '章节', '章'}:
        return 'section'
    return 'appendix'


def find_xrefs(text):
    found = []

    def add_sequence(match, label, sequence):
        kind = xref_kind(label)
        identifiers = list(re.finditer(rf'(?<![\w]){XREF_ID}(?![\w])', sequence, re.I))
        for identifier in identifiers:
            found.append((match.start() + identifier.start(), kind,
                          identifier.group(0).upper(), match.group(0)))

    for match in XREF_EN.finditer(text):
        add_sequence(match, match.group(1), match.group(2))
    for match in XREF_ZH.finditer(text):
        add_sequence(match, match.group(1), match.group(2))
    for match in XREF_ZH_POST.finditer(text):
        found.append((match.start(), 'section', match.group(1).upper(), match.group(0)))
    return sorted(found)


def find_formulas(text):
    return [match.group(1).rstrip('.,;') for match in FORMULA.finditer(text)]


def normalize_units(doc, issue):
    if isinstance(doc, dict):
        rows = doc.get('units')
    elif isinstance(doc, list):
        rows = doc
    else:
        issue('error', 'units_invalid_type', None, 'units.json must be an object with units or a legacy list')
        return []
    if not isinstance(rows, list):
        issue('error', 'units_invalid_type', None, 'units must be a list')
        return []
    if not rows:
        issue('error', 'units_empty', None, 'no source units were supplied')
        return []
    out = []
    seen = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            issue('error', 'unit_invalid_type', None, f'unit #{index} is not an object')
            continue
        raw_pid = row.get('pid', row.get('id'))
        if not isinstance(raw_pid, str) or not raw_pid.strip():
            issue('error', 'unit_pid_missing', None, f'unit #{index} lacks a non-empty string pid')
            pid = f'__INVALID_{index}'
        else:
            pid = raw_pid.strip()
        if pid in seen:
            issue('error', 'duplicate_unit_pid', pid, 'unit pid occurs more than once in units.json')
        seen.add(pid)
        kind = row.get('kind', row.get('type', 'body'))
        if not isinstance(kind, str) or kind.lower() not in ALL_KINDS:
            issue('error', 'unit_kind_invalid', pid, f'invalid unit kind: {kind!r}')
            kind = 'body'
        else:
            kind = kind.lower()
        source = row.get('source', row.get('text', row.get('original', '')))
        if not isinstance(source, str) or not source.strip():
            issue('error', 'unit_source_invalid', pid, 'source must be a non-empty string')
            source = source if isinstance(source, str) else ''
        raw_required = row.get('required', kind != 'meta')
        if not isinstance(raw_required, bool):
            issue('error', 'unit_required_invalid', pid, 'required must be boolean')
            raw_required = kind != 'meta'
        required = raw_required
        if kind != 'meta' and not required:
            issue('error', 'invalid_required_override', pid,
                  f'{kind} cannot be excluded from delivery with required:false')
            required = True
        raw_translate = row.get('translate', kind not in {'meta', 'reference', 'formula'})
        if not isinstance(raw_translate, bool):
            issue('error', 'unit_translate_invalid', pid, 'translate must be boolean')
            raw_translate = kind not in {'meta', 'reference', 'formula'}
        if kind in CONTENT_KINDS and not raw_translate:
            issue('error', 'invalid_translate_override', pid, f'{kind} cannot set translate:false')
            raw_translate = True
        material_id = row.get('material_id', row.get('material'))
        if material_id is not None and (not isinstance(material_id, str) or not material_id.strip()):
            issue('error', 'unit_material_id_invalid', pid, 'material_id must be a non-empty string')
            material_id = None
        elif isinstance(material_id, str):
            material_id = material_id.strip()
        page_value = row.get('page')
        raw_pages = row.get('pages')
        pages = []
        if isinstance(raw_pages, list):
            for value in raw_pages:
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    if value not in pages:
                        pages.append(value)
                else:
                    issue('error', 'unit_pages_invalid', pid, f'invalid page value: {value!r}')
        elif raw_pages is not None:
            issue('error', 'unit_pages_invalid', pid, 'pages must be a list of positive integers')
        if isinstance(page_value, int) and not isinstance(page_value, bool) and page_value > 0:
            if not pages:
                pages = [page_value]
            elif page_value != pages[0]:
                issue('error', 'unit_page_pages_mismatch', pid,
                      'page must equal the first entry of pages; conflicting physical locations are not normalized away')
        elif page_value is not None:
            issue('error', 'unit_page_invalid', pid, 'page must be a positive integer or null')
        page = pages[0] if pages else None
        locator = row.get('locator')
        if not isinstance(locator, str) or not locator.strip():
            if required:
                issue('error', 'locator_missing', pid, 'required unit needs a supplied real locator; no page is invented')
            locator = ''
        else:
            locator = locator.strip()
        locator_pages = [int(value) for value in re.findall(r'(?i)(?<![A-Za-z])p\.\s*(\d+)', locator)]
        if locator_pages:
            if not pages or set(locator_pages) != set(pages):
                issue('error', 'unit_locator_pages_mismatch', pid,
                      f'locator physical pages {locator_pages} must exactly match pages {pages}')
        elif pages and re.search(r'(?i)(?<![A-Za-z])p\.\s*\d+', locator):
            issue('error', 'unit_locator_pages_mismatch', pid, 'locator page could not be parsed')
        block_ids = row.get('source_block_ids', [])
        if not isinstance(block_ids, list) or any(not isinstance(x, str) or not x.strip() for x in block_ids):
            issue('error', 'source_block_ids_invalid', pid, 'source_block_ids must be a list of non-empty strings')
            block_ids = []
        out.append({
            'pid': pid, 'kind': kind, 'section': str(row.get('section') or ''),
            'material_id': material_id, 'page': page, 'pages': pages, 'locator': locator, 'source': source,
            'required': required, 'translate': raw_translate,
            'merge_note': row.get('merge_note'), 'source_block_ids': list(block_ids),
        })
    return out


def normalize_translations(raw, issue):
    if isinstance(raw, dict) and 'translations' in raw:
        raw = raw['translations']
    if isinstance(raw, dict):
        rows = list(raw.items())
    elif isinstance(raw, list):
        rows = [(row.get('pid', row.get('id')), row) if isinstance(row, dict) else (None, row) for row in raw]
    else:
        issue('error', 'translations_invalid_type', None, 'translations.json must contain a list or object')
        return {}
    out = {}
    for pid, value in rows:
        if not isinstance(pid, str) or not pid.strip():
            issue('error', 'translation_pid_missing', None, 'translation entry lacks a valid pid')
            continue
        pid = pid.strip()
        if pid in out:
            issue('error', 'duplicate_translation_pid', pid, 'translation pid occurs more than once')
        data = value if isinstance(value, dict) else {}
        if isinstance(value, str):
            text = value
        elif isinstance(value, dict):
            text = data.get('zh', data.get('translation', data.get('text', data.get('target', ''))))
        else:
            issue('error', 'translation_entry_invalid', pid, 'translation entry must be an object or string')
            text = ''
        if text is None:
            text = ''
        if not isinstance(text, str):
            issue('error', 'translation_type_error', pid, 'translation text must be a string')
            text = ''
        notes_value = data.get('notes', data.get('translation_notes'))
        notes = as_notes(notes_value, issue, pid)
        back_refs = data.get('back_refs', [])
        if not isinstance(back_refs, list):
            issue('error', 'back_refs_invalid', pid, 'back_refs must be a list')
            back_refs = []
        out[pid] = {
            'text': text, 'notes': notes,
            'uncertainty': str(data.get('uncertainty') or ''), 'back_refs': back_refs,
        }
    return out


def normalize_glossary(raw, issue):
    if raw is None:
        return []
    rows = raw.get('terms') if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        issue('error', 'glossary_invalid_type', None, 'glossary must be a list or an object with a terms list')
        return []
    out = []
    by_en = {}
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            issue('error', 'glossary_entry_invalid', None, f'glossary row #{index} is not an object')
            continue
        if row.get('locked') is False:
            continue
        en = row.get('en', row.get('term_en', row.get('term', row.get('source'))))
        zh = row.get('zh', row.get('term_zh', row.get('translation', row.get('target'))))
        if not isinstance(en, str) or not en.strip() or not isinstance(zh, str) or not zh.strip():
            issue('error', 'glossary_entry_invalid', None, f'glossary row #{index} needs non-empty en/zh strings')
            continue
        en, zh = en.strip(), zh.strip()
        if en.lower() in by_en and by_en[en.lower()] != zh:
            issue('error', 'glossary_conflict', None, f'conflicting locked translations for {en!r}')
        by_en[en.lower()] = zh
        out.append({'en': en, 'zh': zh, 'locked': True, 'note': str(row.get('note') or '')})
    return out


def contract_specs(case, issue):
    contract = case.get('output_contract', case.get('outputContract', {}))
    if isinstance(contract, list):
        contract = {'fields': contract}
    if contract is None:
        return []
    if not isinstance(contract, dict):
        issue('error', 'contract_invalid', None, 'output_contract must be an object or field list')
        return []
    property_map = {}
    properties = contract.get('properties', {})
    if not isinstance(properties, dict):
        issue('error', 'contract_invalid', None, 'output_contract.properties must be an object')
        return []
    property_map = {name: value for name, value in properties.items() if isinstance(value, dict)}
    declarations = []
    declared = contract.get('fields')
    if isinstance(declared, dict):
        declarations.extend(declared.items())
        for name, value in declared.items():
            if isinstance(value, dict):
                property_map[name] = {**property_map.get(name, {}), **value}
        declared = list(declared)
    if declared is not None:
        if not isinstance(declared, list):
            issue('error', 'contract_invalid', None, 'declared contract fields must be a list or object')
            return []
        declarations = list(declared)
    required = contract.get('required')
    if required is not None:
        if not isinstance(required, list):
            issue('error', 'contract_invalid', None, 'output_contract.required must be a field list')
            return []
        declarations.extend(required)
    # Properties are declarations too; fields/required/properties form a union and
    # every declaration inherits its same-named property schema.
    declarations.extend(list(properties))
    if not declarations:
        declarations = [key for key in contract if key not in {
            'description', 'type', 'additionalProperties', 'properties', 'required', 'fields'}]
    declared = declarations
    specs, names = [], set()
    for item in declared:
        definition = {}
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            name = item.get('name', item.get('field', item.get('key')))
            definition = item
        else:
            name = None
        if not isinstance(name, str) or not name.strip():
            issue('error', 'contract_field_invalid', None, f'invalid contract field declaration: {item!r}')
            continue
        name = name.strip()
        if name in names:
            continue
        names.add(name)
        definition = {**property_map.get(name, {}), **definition}
        expected = definition.get('type')
        allowed_types = {'string', 'object', 'array', 'boolean', 'number', 'integer', 'null'}
        invalid_type = expected is not None and (
            (isinstance(expected, str) and expected not in allowed_types) or
            (isinstance(expected, list) and (not expected or any(
                not isinstance(value, str) or value not in allowed_types for value in expected))) or
            not isinstance(expected, (str, list)))
        if invalid_type:
            issue('error', 'contract_type_invalid', name, f'invalid JSON Schema type declaration: {expected!r}')
            expected = None
        specs.append({'name': name, 'type': expected})
    return specs


def resolve_name(name):
    if name in ALIASES:
        return name
    low = name.lower()
    for key, names in ALIASES.items():
        if low == key or low in names:
            return key
    return None


def adapt_contract_value(key, value, expected, name, issue):
    if expected is None:
        return value, True
    expected_types = expected if isinstance(expected, list) else [expected]
    expected_types = [x for x in expected_types if isinstance(x, str)]
    if 'null' in expected_types and value is None:
        return None, True
    if 'string' in expected_types and key == 'translation' and isinstance(value, dict):
        return value.get('text', ''), True
    checks = {
        'string': lambda x: isinstance(x, str),
        'object': lambda x: isinstance(x, dict),
        'array': lambda x: isinstance(x, list),
        'boolean': lambda x: isinstance(x, bool),
        'number': lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
        'integer': lambda x: isinstance(x, int) and not isinstance(x, bool),
    }
    for expected_type in expected_types:
        check = checks.get(expected_type)
        if check is None:
            issue('error', 'contract_type_invalid', name, f'unsupported JSON Schema type {expected_type!r}')
            return None, False
        if check(value):
            return value, True
    issue('error', 'contract_type_error', name,
          f'contract field expects {expected_types}, produced {type(value).__name__}')
    return None, False


def extract_records(raw, key):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        if key == 'answer' and 'answer' in raw and any(field in raw for field in ('pid', 'locator', 'quote', 'evidence')):
            return [raw]
        keys = ['answers', 'answer'] if key == 'answer' else ['extraction', 'items', 'results', 'records']
        for candidate in keys:
            if candidate in raw:
                value = raw[candidate]
                return value if isinstance(value, list) else [value]
        return [raw]
    return []


def validate_evidence_record(record, key, by_pid, issue, index):
    label = f'{key}[{index}]'
    if not isinstance(record, dict):
        issue('error', f'{key}_item_invalid', None, f'{label} must be an object')
        return
    answer_value = record.get('answer', record.get('value', record.get('text', record.get('conclusion'))))
    status_value = str(record.get('status') or '').lower()
    not_reported = status_value == 'not_reported' or (
        isinstance(answer_value, str) and answer_value.strip().lower() in {'not_reported', 'not reported', '未报告'})
    if key == 'answer' and (not isinstance(answer_value, str) or not answer_value.strip()):
        issue('error', 'answer_value_missing', record.get('pid'), f'{label} has no non-empty answer/not_reported value')
    if key == 'extraction':
        metadata = {
            'status', 'search_scope', 'uncertainty', 'pid', 'id', 'locator', 'quote', 'evidence',
            'notes', 'note', 'source', 'source_span', 'target_span', 'reviewed', 'verdict', 'back_refs',
        }

        def has_business_value(value):
            if value is None or isinstance(value, str):
                return isinstance(value, str) and bool(value.strip())
            if isinstance(value, (list, dict, tuple, set)):
                return bool(value)
            return True

        business = [value for name, value in record.items()
                    if str(name).lower() not in metadata and has_business_value(value)]
        if not business:
            issue('error', 'extraction_value_missing', record.get('pid'), f'{label} has no non-empty extracted business content')

    def check_evidence(item, suffix):
        pid = item.get('pid')
        locator = item.get('locator')
        quote = item.get('quote')
        if not isinstance(pid, str) or pid not in by_pid:
            issue('error', f'{key}_pid_invalid', pid if isinstance(pid, str) else None, f'{label}{suffix} has an invalid pid')
            return
        unit = by_pid[pid]
        if not isinstance(locator, str) or not locator.strip() or locator.strip() != unit['locator']:
            issue('error', f'{key}_locator_invalid', pid, f'{label}{suffix} locator does not match the source unit')
        if not isinstance(quote, str) or not quote.strip() or quote not in unit['source']:
            issue('error', f'{key}_quote_invalid', pid, f'{label}{suffix} quote is not a real substring of the source')

    evidence = record.get('evidence')
    if evidence is not None:
        if not isinstance(evidence, list) or not evidence:
            issue('error', f'{key}_evidence_invalid', record.get('pid'),
                  f'{label} evidence must be a non-empty list of evidence objects')
        else:
            for sub_index, item in enumerate(evidence):
                check_evidence(item if isinstance(item, dict) else {}, f'.evidence[{sub_index}]')
    else:
        check_evidence(record, '')
    if not_reported:
        scope = record.get('search_scope')
        if not ((isinstance(scope, str) and scope.strip()) or
                (isinstance(scope, list) and scope and all(isinstance(item, str) and item.strip() for item in scope))):
            issue('error', 'not_reported_scope_missing', record.get('pid'),
                  f'{label} needs a concrete search_scope; every list item must be a non-empty string')
        if not isinstance(record.get('uncertainty'), str) or not record.get('uncertainty').strip():
            issue('error', 'not_reported_uncertainty_missing', record.get('pid'), f'{label} needs explicit uncertainty')


def input_questions(case):
    """Return stable question ids from an explicit list or unambiguous Qn markers."""
    containers = [case]
    if isinstance(case.get('input'), dict):
        containers.append(case['input'])
    if isinstance(case.get('task'), dict):
        containers.append(case['task'])
    for container in containers:
        for key in ('questions', 'question_list'):
            rows = container.get(key)
            if isinstance(rows, list) and rows:
                result = []
                for index, row in enumerate(rows, 1):
                    qid = row.get('question_id', row.get('id')) if isinstance(row, dict) else None
                    if qid is None:
                        qid = f'Q{index}'
                    result.append(str(qid))
                return result
    task = case.get('task')
    if isinstance(task, str):
        markers = list(re.finditer(r'(?i)(?<![A-Za-z0-9])Q(\d+)\s*[:：.]?', task))
        if markers:
            return [f'Q{match.group(1)}' for match in markers]
    return []


def audit_question_completeness(case, records, issue):
    questions = input_questions(case)
    if not questions:
        return
    expected = set(questions)
    seen = Counter()
    for record in records:
        qid = record.get('question_id') if isinstance(record, dict) else None
        if not isinstance(qid, str) or not qid.strip():
            issue('error', 'answer_question_id_missing', None,
                  'every answer must carry the question_id from the input question list')
            continue
        qid = qid.strip()
        seen[qid] += 1
        if qid not in expected:
            issue('error', 'answer_question_id_unknown', qid, 'answer question_id is not declared by the input')
    for qid in questions:
        if seen[qid] != 1:
            issue('error', 'answer_question_missing' if seen[qid] == 0 else 'answer_question_duplicate', qid,
                  f'question {qid} requires exactly one answer; found {seen[qid]}')


def load_relation_reviews(raw, issue):
    if raw is None:
        return []
    rows = raw.get('reviews', raw.get('relation_reviews')) if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        issue('error', 'relation_reviews_invalid', None, 'relation_reviews.json must be a list or contain reviews')
        return []
    return rows


def audit_source_scope(case, units_doc, units, work, issue):
    unit_pages = {page for unit in units for page in unit['pages']}
    raw_verified = None
    raw_text = None
    if isinstance(units_doc, dict) and 'raw_source_text' in units_doc:
        raw_text = units_doc.get('raw_source_text')
        if not isinstance(raw_text, str):
            issue('error', 'raw_source_text_invalid', None, 'raw_source_text must be a string')
            raw_verified = False
            raw_text = None

    blocks_raw, blocks_load = read_json(os.path.join(work, 'source_blocks.json'))
    if blocks_load == 'invalid':
        issue('error', 'source_blocks_invalid_json', None, 'source_blocks.json is invalid JSON')
    block_rows = blocks_raw.get('blocks') if isinstance(blocks_raw, dict) else blocks_raw
    blocks_checked = blocks_raw is not None
    accounted_pages = set()
    blocks_valid = True
    blocks = {}
    included_owner = {}
    if blocks_checked:
        if not isinstance(block_rows, list):
            issue('error', 'source_blocks_invalid_type', None, 'source_blocks must contain a blocks list')
            block_rows = []
            blocks_valid = False
        links = defaultdict(list)
        unit_order = {unit['pid']: index for index, unit in enumerate(units)}
        by_pid = {unit['pid']: unit for unit in units}
        for unit in units:
            for block_id in unit['source_block_ids']:
                links[block_id].append(unit['pid'])
        for index, row in enumerate(block_rows, 1):
            if not isinstance(row, dict):
                issue('error', 'source_block_invalid', None, f'block #{index} is not an object')
                blocks_valid = False
                continue
            block_id = row.get('block_id')
            if not isinstance(block_id, str) or not block_id.strip():
                issue('error', 'source_block_invalid', None, f'block #{index} lacks block_id')
                blocks_valid = False
                continue
            block_id = block_id.strip()
            if block_id in blocks:
                issue('error', 'duplicate_source_block_id', block_id, 'duplicate source block_id')
                blocks_valid = False
            blocks[block_id] = row
            declared_pids = row.get('unit_pids', [])
            if not isinstance(declared_pids, list):
                issue('error', 'source_block_pids_invalid', block_id, 'unit_pids must be a list')
                declared_pids = []
                blocks_valid = False
            for pid in declared_pids:
                if pid not in by_pid:
                    issue('error', 'source_block_unknown_pid', pid, f'block {block_id} references unknown pid')
                    blocks_valid = False
                elif pid not in links[block_id]:
                    links[block_id].append(pid)
        for block_id in links:
            if block_id not in blocks:
                issue('error', 'source_block_id_unknown', block_id, 'unit references an undeclared source block')
                blocks_valid = False
        linked_units = set()
        for block_id, row in blocks.items():
            excluded = row.get('excluded', row.get('exclude', False))
            if not isinstance(excluded, bool):
                issue('error', 'source_block_exclusion_invalid', block_id, 'excluded must be boolean')
                excluded = False
                blocks_valid = False
            reason = row.get('exclusion_reason')
            text = row.get('text', row.get('source', row.get('raw_text', '')))
            pids = sorted(set(links.get(block_id, [])), key=lambda pid: unit_order.get(pid, 10**9))
            valid = True
            if excluded:
                if not isinstance(reason, str) or not reason.strip():
                    issue('error', 'source_block_exclusion_reason_missing', block_id, 'excluded block needs exclusion_reason')
                    valid = False
                if pids:
                    issue('error', 'source_block_exclusion_conflict', block_id, 'excluded block cannot also be linked to units')
                    valid = False
            else:
                for pid in pids:
                    if by_pid[pid]['kind'] == 'meta':
                        continue
                    if pid in included_owner and included_owner[pid] != block_id:
                        issue('error', 'source_block_duplicate_unit', pid,
                              f'non-meta unit belongs to both {included_owner[pid]} and {block_id}; cross-block accounting is forbidden')
                        valid = False
                    else:
                        included_owner[pid] = block_id
                if not isinstance(text, str) or not text.strip():
                    issue('error', 'source_block_text_missing', block_id, 'included block needs source text')
                    valid = False
                if not pids:
                    issue('error', 'source_block_uncovered', block_id, 'included block has no linked unit pids')
                    valid = False
                else:
                    combined = ''.join(by_pid[pid]['source'] for pid in pids)
                    if normalize_scope(combined) != normalize_scope(text):
                        issue('error', 'source_block_coverage_mismatch', block_id,
                              'ordered linked unit sources do not fully cover block text')
                        valid = False
                    linked_units.update(pids)
            pages = row.get('pages', [row.get('page')] if row.get('page') is not None else [])
            if isinstance(pages, list) and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in pages):
                if not excluded and pids:
                    unit_block_pages = {page for pid in pids for page in by_pid[pid]['pages']}
                    if set(pages) != unit_block_pages:
                        issue('error', 'source_block_pages_mismatch', block_id,
                              f'block pages {sorted(set(pages))} must equal linked unit pages {sorted(unit_block_pages)}')
                        valid = False
                if valid:
                    accounted_pages.update(pages)
            elif pages:
                issue('error', 'source_block_pages_invalid', block_id, 'block pages must be positive integers')
                blocks_valid = False
            if not valid:
                blocks_valid = False
        for unit in units:
            if unit['kind'] != 'meta' and unit['pid'] not in linked_units:
                issue('error', 'unit_source_block_missing', unit['pid'], 'unit is not reconciled to an included source block')
                blocks_valid = False
    if raw_text is not None:
        if blocks_checked:
            block_texts = []
            for row in blocks.values():
                value = row.get('text', row.get('source', row.get('raw_text', '')))
                block_texts.append(value if isinstance(value, str) else '')
            raw_verified = normalize_scope(raw_text) == normalize_scope(''.join(block_texts))
            coverage_detail = 'normalized raw_source_text is not completely covered by ordered included/excluded source blocks'
        else:
            units_norm = normalize_scope(''.join(unit['source'] for unit in units))
            raw_verified = normalize_scope(raw_text) == units_norm
            coverage_detail = 'normalized raw_source_text is not completely covered by ordered unit sources'
        if not raw_verified:
            issue('error', 'source_coverage_mismatch', None, coverage_detail)
    declared_pages = []
    materials = []
    for container in (case, units_doc if isinstance(units_doc, dict) else {}):
        value = container.get('materials', container.get('material', []))
        if isinstance(value, list):
            materials.extend(value)
        elif isinstance(value, dict):
            materials.append(value)
        elif isinstance(value, str) and value.strip():
            materials.append({'path': value})
    for material in materials:
        if not isinstance(material, dict):
            continue
        for key in ('pages', 'page_count', 'num_pages', 'pdf_pages'):
            value = material.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                declared_pages.append(value)
                break
    if materials and raw_verified is not True and not (blocks_checked and blocks_valid):
        issue('error', 'source_scope_unverified', None,
              'declared scientific materials require verified complete raw_source_text and/or valid source_blocks')
    for count in declared_pages:
        expected_pages = set(range(1, count + 1))
        for page in sorted(unit_pages):
            if page > count:
                issue('error', 'unit_page_out_of_scope', None,
                      f'unit page {page} exceeds declared PDF page count {count}')
        if not expected_pages.issubset(unit_pages):
            block_evidence = expected_pages.issubset(accounted_pages)
            if not block_evidence:
                issue('error', 'source_scope_unverified', None,
                      f'case declares {count} PDF pages but units/source blocks do not account for every page')
    scope_errors = {'raw_source_text_invalid', 'source_coverage_mismatch', 'source_blocks_invalid_json',
                    'source_blocks_invalid_type', 'source_block_invalid', 'duplicate_source_block_id',
                    'source_block_pids_invalid', 'source_block_unknown_pid', 'source_block_id_unknown',
                    'source_block_exclusion_invalid', 'source_block_exclusion_reason_missing',
                    'source_block_exclusion_conflict', 'source_block_text_missing', 'source_block_uncovered',
                    'source_block_coverage_mismatch', 'source_block_pages_invalid', 'source_block_pages_mismatch',
                    'source_block_duplicate_unit', 'unit_source_block_missing',
                    'source_scope_unverified', 'unit_page_out_of_scope'}
    return {
        'raw_source_checked': raw_verified is not None, 'raw_source_verified': raw_verified,
        'source_blocks_checked': blocks_checked, 'source_blocks_verified': blocks_valid if blocks_checked else None,
        'unit_pages': sorted(unit_pages), 'source_block_pages': sorted(accounted_pages),
        'declared_pdf_pages': declared_pages, 'supported_scope_checks': sorted(scope_errors),
        'scope_error_kinds': sorted(scope_errors),
    }


def units_md_projection(units):
    lines = ['# Units — synchronized projection; units.json is authoritative', '']
    for unit in units:
        pages = ','.join(str(page) for page in unit['pages']) or '-'
        source = re.sub(r'\s+', ' ', unit['source']).strip()
        lines.append(f"{unit['pid']} · {unit['kind']} · {unit.get('material_id') or '-'} · "
                     f"{pages} · {unit['locator']} · {source}")
    return '\n'.join(lines) + '\n'


def sync_units_md(work, units, issue):
    if not units:
        return False
    projection = units_md_projection(units)
    path = os.path.join(work, 'units.md')
    try:
        if os.path.exists(path):
            with open(path, encoding='utf-8') as handle:
                current = handle.read()
            if current.replace('\r\n', '\n') != projection:
                issue('error', 'units_md_out_of_sync', None,
                      'units.md must be regenerated from the current units.json machine truth')
        with open(path, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(projection)
        return True
    except (OSError, UnicodeError) as exc:
        issue('error', 'units_md_projection_failed', None, f'cannot synchronize units.md: {exc}')
        return False


def material_rows(case, units_doc):
    rows = []
    for container in (case, units_doc if isinstance(units_doc, dict) else {}):
        value = container.get('materials', container.get('material', []))
        if isinstance(value, list):
            candidates = value
        elif value:
            candidates = [value]
        else:
            candidates = []
        for row in candidates:
            if isinstance(row, str) and row.strip():
                row = {'path': row}
            if not isinstance(row, dict):
                continue
            normalized = dict(row)
            path = row.get('path', row.get('file'))
            key = (row.get('material_id', row.get('id')), path)
            if not any((old.get('material_id', old.get('id')), old.get('path', old.get('file'))) == key
                       for old in rows):
                rows.append(normalized)
    return rows


def extract_actual_material(path):
    """Open and extract a real local file; return text, physical pages and extractor."""
    lower = path.lower()
    if lower.endswith('.pdf'):
        try:
            proc = subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True,
                                  timeout=60, check=False)
            if proc.returncode == 0:
                text = proc.stdout.decode('utf-8', errors='strict')
                pages = text.split('\f')
                if pages and not pages[-1].strip():
                    pages.pop()
                return text, len(pages), 'pdftotext -layout', None
            tool_error = f'pdftotext exit {proc.returncode}: ' + proc.stderr.decode('utf-8', errors='replace').strip()
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            tool_error = f'pdftotext unavailable/failed: {exc}'
        try:
            import fitz
            with fitz.open(path) as document:
                pages = [page.get_text('text') for page in document]
            return '\f'.join(pages) + '\f', len(pages), 'PyMuPDF get_text', None
        except Exception as exc:
            return None, None, None, f'{tool_error}; PyMuPDF fallback: {type(exc).__name__}: {exc}'
    try:
        with open(path, 'rb') as handle:
            payload = handle.read()
        text = payload.decode('utf-8-sig')
        return text, None, 'UTF-8 text reader', None
    except (OSError, UnicodeError) as exc:
        return None, None, None, f'text extraction failed: {type(exc).__name__}: {exc}'


def exclusion_is_auditable(text, reason):
    if not isinstance(reason, str) or len(reason.strip()) < 6 or reason.strip().lower() in {'skip', 'omit', 'exclude'}:
        return False
    if re.search(r'(?i)\b(?:results?|abstract|introduction|methods?|discussion|conclusions?|caption|footnote)\b|正文|结果|图注|脚注', text):
        return False
    if not normalize_scope(text):
        return bool(re.search(r'(?i)blank|empty|空白', reason))
    header = re.search(
        r'(?i)running\s+(?:header|footer)|page\s+(?:header|footer)|publisher\s+(?:header|footer)|'
        r'重复.{0,20}(?:页眉|页脚)|出版商页眉|刊头|页眉|页脚', (text or '') + '\n' + reason)
    return bool(header and len(text) <= 300 and len(normalize_scope(text)) <= 240)


def audit_source_scope_v3(case, units_doc, units, work, issue):
    raw_text = None
    raw_structure_valid = None
    if isinstance(units_doc, dict) and 'raw_source_text' in units_doc:
        raw_text = units_doc.get('raw_source_text')
        if not isinstance(raw_text, str):
            issue('error', 'raw_source_text_invalid', None, 'raw_source_text must be a string')
            raw_structure_valid = False
            raw_text = None

    declared = material_rows(case, units_doc)
    materials = []
    material_by_id = {}
    for index, row in enumerate(declared, 1):
        mid = row.get('material_id', row.get('id', f'M{index:03d}'))
        if not isinstance(mid, str) or not mid.strip():
            issue('error', 'material_id_invalid', None, 'material_id must be a non-empty string')
            mid = f'__INVALID_MATERIAL_{index}'
        mid = mid.strip()
        if mid in material_by_id:
            issue('error', 'duplicate_material_id', mid, 'material_id occurs more than once')
        raw_path = row.get('path', row.get('file'))
        record = {'material_id': mid, 'path': raw_path, 'sha256': None,
                  'physical_pages': None, 'extractor': None, 'verified': False}
        material_by_id[mid] = record
        materials.append(record)
        if not isinstance(raw_path, str) or not raw_path.strip():
            issue('error', 'material_path_missing', mid, 'declared material needs an actual local path')
            continue
        path = raw_path.strip()
        if not os.path.isabs(path):
            path = os.path.abspath(os.path.join(work, '..', path))
        path = os.path.abspath(path)
        record['path'] = path
        if not os.path.isfile(path):
            issue('error', 'material_path_missing', mid, f'actual material does not exist or is not a file: {path}')
            continue
        try:
            with open(path, 'rb') as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            record['sha256'] = digest
        except OSError as exc:
            issue('error', 'material_read_failed', mid, f'cannot hash actual material: {exc}')
            continue
        declared_hash = row.get('sha256')
        if declared_hash is not None:
            if not isinstance(declared_hash, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', declared_hash):
                issue('error', 'material_sha256_invalid', mid, 'declared sha256 must be 64 hexadecimal characters')
            elif declared_hash.lower() != digest:
                issue('error', 'material_sha256_mismatch', mid, 'actual material SHA256 differs from declaration')
        text, physical_pages, extractor, extract_error = extract_actual_material(path)
        if extract_error:
            issue('error', 'material_extraction_failed', mid, extract_error)
            continue
        record.update(text=text, physical_pages=physical_pages, extractor=extractor)
        declared_pages = None
        for key in ('pages', 'page_count', 'num_pages', 'pdf_pages'):
            value = row.get(key)
            if value is not None:
                if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                    issue('error', 'material_page_count_invalid', mid, 'declared physical page count must be positive')
                else:
                    declared_pages = value
                break
        if physical_pages is not None:
            if declared_pages is not None and declared_pages != physical_pages:
                issue('error', 'material_page_count_mismatch', mid,
                      f'declared {declared_pages} pages but extractor found {physical_pages}')
            record['declared_pages'] = declared_pages
        record['verified'] = True

    # Bind each unit to one actual material.  A single-material workflow may omit
    # the repeated id; multi-material workflows cannot use global page numbering.
    for unit in units:
        mid = unit.get('material_id')
        if mid is None and len(materials) == 1:
            mid = materials[0]['material_id']
            unit['material_id'] = mid
        if materials and mid is None:
            issue('error', 'unit_material_missing', unit['pid'], 'multi-material units need material_id')
        elif mid is not None and mid not in material_by_id:
            issue('error', 'unit_material_unknown', unit['pid'], f'unknown material_id: {mid}')

    blocks_raw, blocks_load = read_json(os.path.join(work, 'source_blocks.json'))
    if blocks_load == 'invalid':
        issue('error', 'source_blocks_invalid_json', None, 'source_blocks.json is invalid JSON')
    block_rows = blocks_raw.get('blocks') if isinstance(blocks_raw, dict) else blocks_raw
    blocks_checked = blocks_raw is not None
    blocks_valid = blocks_checked
    blocks = {}
    included_owner = {}
    accounted_by_material = defaultdict(set)
    block_text_by_material = defaultdict(list)
    by_pid = {unit['pid']: unit for unit in units}
    unit_order = {unit['pid']: index for index, unit in enumerate(units)}
    links = defaultdict(list)
    for unit in units:
        for block_id in unit['source_block_ids']:
            links[block_id].append(unit['pid'])
    linked_units = set()
    if blocks_checked:
        if not isinstance(block_rows, list):
            issue('error', 'source_blocks_invalid_type', None, 'source_blocks must contain a blocks list')
            block_rows = []
            blocks_valid = False
        for index, row in enumerate(block_rows, 1):
            if not isinstance(row, dict):
                issue('error', 'source_block_invalid', None, f'block #{index} is not an object')
                blocks_valid = False
                continue
            block_id = row.get('block_id')
            if not isinstance(block_id, str) or not block_id.strip():
                issue('error', 'source_block_invalid', None, f'block #{index} lacks a non-empty block_id')
                blocks_valid = False
                continue
            block_id = block_id.strip()
            if block_id in blocks:
                issue('error', 'duplicate_source_block_id', block_id, 'duplicate source block_id')
                blocks_valid = False
                continue
            blocks[block_id] = row
            declared_pids = row.get('unit_pids', [])
            if not isinstance(declared_pids, list) or any(not isinstance(pid, str) or not pid.strip() for pid in declared_pids):
                issue('error', 'source_block_pids_invalid', block_id,
                      'unit_pids must be a list containing only non-empty strings')
                declared_pids = []
                blocks_valid = False
            for pid in declared_pids:
                if pid not in by_pid:
                    issue('error', 'source_block_unknown_pid', pid, f'block {block_id} references unknown pid')
                    blocks_valid = False
                elif pid not in links[block_id]:
                    links[block_id].append(pid)
        for block_id in links:
            if block_id not in blocks:
                issue('error', 'source_block_id_unknown', block_id, 'unit references an undeclared source block')
                blocks_valid = False
        for block_id, row in blocks.items():
            excluded = row.get('excluded', row.get('exclude', False))
            reason = row.get('exclusion_reason')
            text = row.get('text', row.get('source', row.get('raw_text', '')))
            mid = row.get('material_id')
            if mid is None and len(materials) == 1:
                mid = materials[0]['material_id']
            if not isinstance(text, str):
                issue('error', 'source_block_text_missing', block_id, 'block text must be a string')
                text = ''
                blocks_valid = False
            if not isinstance(excluded, bool):
                issue('error', 'source_block_exclusion_invalid', block_id, 'excluded must be boolean')
                excluded = False
                blocks_valid = False
            pids = sorted(set(links.get(block_id, [])), key=lambda pid: unit_order.get(pid, 10**9))
            valid = True
            if excluded:
                if not exclusion_is_auditable(text, reason):
                    issue('error', 'source_block_exclusion_forbidden', block_id,
                          'only blank pages or short, specifically justified running headers/footers may be excluded')
                    valid = False
                if pids:
                    issue('error', 'source_block_exclusion_conflict', block_id, 'excluded block cannot link units')
                    valid = False
            else:
                for pid in pids:
                    if by_pid[pid]['kind'] == 'meta':
                        continue
                    if pid in included_owner and included_owner[pid] != block_id:
                        issue('error', 'source_block_duplicate_unit', pid, 'non-meta unit is accounted in multiple blocks')
                        valid = False
                    else:
                        included_owner[pid] = block_id
                if not text.strip():
                    issue('error', 'source_block_text_missing', block_id, 'included block needs non-empty source text')
                    valid = False
                if not pids:
                    issue('error', 'source_block_uncovered', block_id, 'included block has no linked unit pids')
                    valid = False
                else:
                    combined = ''.join(by_pid[pid]['source'] for pid in pids)
                    if normalize_scope(combined) != normalize_scope(text):
                        issue('error', 'source_block_coverage_mismatch', block_id,
                              'ordered linked unit sources do not fully cover block text')
                        valid = False
                    linked_units.update(pids)
            pages = row.get('pages', [row.get('page')] if row.get('page') is not None else [])
            if not isinstance(pages, list) or any(not isinstance(page, int) or isinstance(page, bool) or page <= 0 for page in pages):
                issue('error', 'source_block_pages_invalid', block_id, 'block pages must be positive integers')
                pages = []
                valid = False
            if not excluded and pids:
                unit_block_pages = {page for pid in pids for page in by_pid[pid]['pages']}
                if set(pages) != unit_block_pages:
                    issue('error', 'source_block_pages_mismatch', block_id,
                          f'block pages {sorted(set(pages))} must equal linked unit pages {sorted(unit_block_pages)}')
                    valid = False
                for pid in pids:
                    if mid is not None and by_pid[pid].get('material_id') != mid:
                        issue('error', 'source_block_material_mismatch', block_id,
                              'block and linked units must have the same material_id')
                        valid = False
            if materials:
                if not isinstance(mid, str) or mid not in material_by_id:
                    issue('error', 'source_block_material_invalid', block_id, 'block needs a valid material_id')
                    valid = False
                else:
                    material = material_by_id[mid]
                    if material.get('physical_pages') is not None:
                        if not pages:
                            issue('error', 'source_block_pages_invalid', block_id, 'PDF block needs local physical pages')
                            valid = False
                        for page in pages:
                            if page > material['physical_pages']:
                                issue('error', 'source_block_page_out_of_scope', block_id,
                                      f'local page {page} exceeds actual {material["physical_pages"]} pages')
                                valid = False
                    if valid and material.get('verified'):
                        actual = material.get('text') or ''
                        if normalize_scope(text) not in normalize_scope(actual):
                            issue('error', 'source_block_not_in_material', block_id,
                                  'block text is not present in the actual extracted material')
                            valid = False
                        if valid:
                            accounted_by_material[mid].update(pages)
                            block_text_by_material[mid].append(text)
            elif valid:
                block_text_by_material[''].append(text)
            if not valid:
                blocks_valid = False
        for unit in units:
            if unit['kind'] != 'meta' and unit['pid'] not in linked_units:
                issue('error', 'unit_source_block_missing', unit['pid'], 'unit is not reconciled to an included source block')
                blocks_valid = False

    if raw_text is not None:
        if blocks_checked:
            ordered_text = ''.join((row.get('text', row.get('source', row.get('raw_text', '')))
                                    if isinstance(row, dict) else '') for row in (block_rows or []))
            raw_structure_valid = normalize_scope(raw_text) == normalize_scope(ordered_text)
            detail = 'raw_source_text differs from ordered included/excluded blocks'
        else:
            raw_structure_valid = normalize_scope(raw_text) == normalize_scope(''.join(unit['source'] for unit in units))
            detail = 'raw_source_text differs from ordered unit sources'
        if not raw_structure_valid:
            issue('error', 'source_coverage_mismatch', None, detail)

    raw_verified = raw_structure_valid
    materials_verified = None
    if materials:
        materials_verified = True
        actual_all = ''.join(material.get('text') or '' for material in materials)
        if raw_text is not None and normalize_scope(raw_text) != normalize_scope(actual_all):
            issue('error', 'raw_material_mismatch', None,
                  'raw_source_text must be the normalized full text extracted from the declared actual materials')
            raw_verified = False
            materials_verified = False
        if blocks_checked:
            for material in materials:
                mid = material['material_id']
                if not material.get('verified') or normalize_scope(''.join(block_text_by_material[mid])) != normalize_scope(material.get('text') or ''):
                    issue('error', 'blocks_material_mismatch', mid,
                          'ordered blocks must cover the complete actual extracted text for this material')
                    blocks_valid = False
                    materials_verified = False
        for material in materials:
            mid = material['material_id']
            if not material.get('verified'):
                materials_verified = False
                continue
            physical = material.get('physical_pages')
            assigned = [unit for unit in units if unit.get('material_id') == mid]
            unit_pages = {page for unit in assigned for page in unit['pages']}
            if physical is not None:
                for page in sorted(unit_pages):
                    if page > physical:
                        issue('error', 'unit_page_out_of_scope', mid,
                              f'local unit page {page} exceeds actual physical page count {physical}')
                        materials_verified = False
                expected = set(range(1, physical + 1))
                if not expected.issubset(unit_pages | accounted_by_material[mid]):
                    issue('error', 'source_scope_unverified', mid,
                          f'not every actual local page 1..{physical} is accounted for this material')
                    materials_verified = False
            else:
                if any(unit['pages'] for unit in assigned):
                    issue('error', 'text_material_pages_forbidden', mid,
                          'unpaginated text materials must use line/block locators and empty pages')
                    materials_verified = False
        if raw_verified is not True and not (blocks_checked and blocks_valid):
            issue('error', 'source_scope_unverified', None,
                  'actual declared materials require complete raw_source_text or valid source_blocks')
            materials_verified = False
        if raw_verified is not True and not blocks_checked:
            raw_verified = False
    elif blocks_checked:
        # Preserve the deterministic raw/block consistency checks for synthetic cases
        # without declared scientific materials.
        if raw_text is None:
            joined = ''.join(row.get('text', '') for row in blocks.values() if isinstance(row, dict))
            if not joined:
                blocks_valid = False

    unit_pages_by_material = {mid: sorted({page for unit in units if unit.get('material_id') == mid
                                          for page in unit['pages']}) for mid in material_by_id}
    return {
        'raw_source_checked': raw_verified is not None, 'raw_source_verified': raw_verified,
        'source_blocks_checked': blocks_checked, 'source_blocks_verified': blocks_valid if blocks_checked else None,
        'materials_verified': materials_verified,
        'materials': [{key: value for key, value in row.items() if key != 'text'} for row in materials],
        'unit_pages_by_material': unit_pages_by_material,
        'source_block_pages_by_material': {key: sorted(value) for key, value in accounted_by_material.items()},
        'declared_pdf_pages': [row.get('physical_pages') for row in materials if row.get('physical_pages') is not None],
    }


def main(args):
    started = time.time()
    errors, warnings, items = [], [], []

    def issue(level, kind, pid, detail):
        row = {'level': level, 'kind': kind, 'pid': pid, 'detail': detail}
        (errors if level == 'error' else warnings).append(row)

    case, case_load = read_json(args.case)
    if case_load == 'missing':
        issue('error', 'case_missing', None, 'required case.json is missing')
        case = {}
    elif case_load == 'invalid':
        issue('error', 'case_invalid_json', None, 'required case.json is invalid JSON')
        case = {}
    if not isinstance(case, dict):
        issue('error', 'case_invalid_type', None, 'top-level case.json must be an object')
        case = {}
    case_id = case.get('case_id', case.get('id'))
    if not isinstance(case_id, str) or not case_id.strip():
        issue('error', 'case_id_missing', None, 'case_id must be a non-empty string')
        case_id = case_id if isinstance(case_id, str) else None
    specs = contract_specs(case, issue)

    units_doc, units_load = read_json(os.path.join(args.work, 'units.json'))
    if units_load == 'missing':
        issue('error', 'units_missing', None, 'required units.json is missing')
        if os.path.isfile(os.path.join(args.work, 'units.md')):
            issue('error', 'units_md_adapter_required', None,
                  'units.md is only a readable projection; rebuild units.json from the structured source instead of running MD-only')
        units_doc = {}
    elif units_load == 'invalid':
        issue('error', 'units_invalid_json', None, 'required units.json is invalid JSON')
        units_doc = {}
    units = normalize_units(units_doc, issue) if units_doc is not None else []
    sync_units_md(args.work, units, issue)
    by_pid = {}
    for unit in units:
        by_pid.setdefault(unit['pid'], unit)

    raw_translations, translations_load = read_json(os.path.join(args.work, 'translations.json'))
    if translations_load == 'missing':
        issue('error', 'translations_missing', None, 'required translations.json is missing')
        raw_translations = {}
    elif translations_load == 'invalid':
        issue('error', 'translations_invalid_json', None, 'required translations.json is invalid JSON')
        raw_translations = {}
    translations = normalize_translations(raw_translations, issue)

    glossary_path = os.path.join(args.work, 'glossary.json')
    raw_glossary, glossary_load = read_json(glossary_path)
    if glossary_load == 'missing':
        glossary_path = os.path.join(args.work, 'glossary_work.json')
        raw_glossary, glossary_load = read_json(glossary_path)
    if glossary_load == 'invalid':
        issue('error', 'glossary_invalid_json', None, 'glossary JSON is invalid; it is not treated as an empty glossary')
        raw_glossary = None
    glossary = normalize_glossary(raw_glossary, issue)

    relation_raw, relation_load = read_json(os.path.join(args.work, 'relation_reviews.json'))
    if relation_load == 'invalid':
        issue('error', 'relation_reviews_invalid_json', None, 'relation_reviews.json is invalid JSON')
    reviews = load_relation_reviews(relation_raw, issue)
    valid_reviews = []
    final_targets = {}
    for unit in units:
        translation = translations.get(unit['pid'], {})
        final_targets[unit['pid']] = translation.get('text', '')
    for index, review in enumerate(reviews):
        label = f'relation_reviews[{index}]'
        if not isinstance(review, dict):
            issue('error', 'relation_review_invalid', None, f'{label} is not an object')
            continue
        pid = review.get('pid')
        relation = review.get('relation')
        source_span = review.get('source_span')
        target_span = review.get('target_span')
        valid = True
        pid_valid = isinstance(pid, str) and bool(pid.strip()) and pid in by_pid
        relation_valid = isinstance(relation, str) and bool(relation.strip()) and relation in {name for name, _ in RELATION_PATTERNS}
        if not pid_valid:
            issue('error', 'relation_review_invalid', pid if isinstance(pid, str) else None,
                  f'{label} requires a non-empty string pid belonging to units.json')
            valid = False
        if not relation_valid:
            issue('error', 'relation_review_invalid', pid if isinstance(pid, str) else None,
                  f'{label} requires a non-empty valid string relation')
            valid = False
        if review.get('reviewed') is not True or review.get('verdict') != 'pass':
            issue('error', 'relation_review_invalid', pid if isinstance(pid, str) else None,
                  f'{label} requires reviewed:true and verdict:pass')
            valid = False
        if not isinstance(source_span, str) or not source_span.strip() or (
                pid_valid and source_span not in by_pid[pid]['source']):
            issue('error', 'relation_review_source_span_invalid', pid if isinstance(pid, str) else None,
                  f'{label} source_span is not a real source substring')
            valid = False
        if not isinstance(target_span, str) or not target_span.strip() or (
                pid_valid and target_span not in final_targets.get(pid, '')):
            issue('error', 'relation_review_target_span_invalid', pid if isinstance(pid, str) else None,
                  f'{label} target_span is not a real final-target substring')
            valid = False
        occurrence = None
        if pid_valid and isinstance(source_span, str) and source_span in by_pid[pid]['source']:
            source = by_pid[pid]['source']
            starts = [found.start() for found in re.finditer(re.escape(source_span), source)]
            start_value, end_value = review.get('source_start'), review.get('source_end')
            if start_value is not None or end_value is not None:
                if (not isinstance(start_value, int) or isinstance(start_value, bool) or
                        not isinstance(end_value, int) or isinstance(end_value, bool) or
                        start_value < 0 or end_value != start_value + len(source_span) or
                        source[start_value:end_value] != source_span):
                    issue('error', 'relation_review_occurrence_invalid', pid,
                          f'{label} source_start/source_end must uniquely delimit the exact source_span')
                    valid = False
                else:
                    occurrence = (start_value, end_value)
            elif review.get('source_occurrence') is not None:
                occurrence_index = review.get('source_occurrence')
                if (not isinstance(occurrence_index, int) or isinstance(occurrence_index, bool) or
                        occurrence_index < 0 or occurrence_index >= len(starts)):
                    issue('error', 'relation_review_occurrence_invalid', pid,
                          f'{label} source_occurrence must be a valid zero-based exact-span occurrence index')
                    valid = False
                else:
                    start_value = starts[occurrence_index]
                    occurrence = (start_value, start_value + len(source_span))
            elif len(starts) == 1:
                occurrence = (starts[0], starts[0] + len(source_span))
            else:
                issue('error', 'relation_review_occurrence_ambiguous', pid,
                      f'{label} repeated source_span needs source_start/source_end or source_occurrence')
                valid = False
            if relation_valid:
                pattern = dict(RELATION_PATTERNS)[relation]
                trigger_count = sum(1 for _ in pattern.finditer(source_span))
                if trigger_count > 1:
                    issue('error', 'relation_review_multiple_occurrences', pid,
                          f'{label} one review may clear exactly one source trigger occurrence')
                    valid = False
        if relation == 'negation' and isinstance(source_span, str) and isinstance(target_span, str):
            source_negated = any(name == 'negation' and pattern.search(source_span)
                                 for name, pattern in RELATION_PATTERNS)
            if source_negated and not NEGATION_TARGET.search(target_span):
                issue('error', 'relation_review_target_negation_missing', pid if isinstance(pid, str) else None,
                      f'{label} target_span lacks a reasonable negation for the explicit negative source_span')
                valid = False
        if valid:
            stored_review = dict(review)
            stored_review['_occurrence_start'], stored_review['_occurrence_end'] = occurrence
            valid_reviews.append(stored_review)

    for pid in sorted(set(translations) - set(by_pid)):
        issue('error', 'unknown_pid', pid, 'translation pid does not exist in units.json')

    pairs, evidence = [], []
    term_occurrences = Counter()
    term_units = defaultdict(set)
    target_lang = case.get('target_language', case.get('target_lang', case.get('output_language', 'zh')))
    if not isinstance(target_lang, str):
        target_lang = str(target_lang)
    for unit in units:
        pid = unit['pid']
        translation = translations.get(pid, {'text': '', 'notes': [], 'uncertainty': '', 'back_refs': []})
        supplied_target = translation['text']
        target = supplied_target
        backfilled = unit['kind'] in BACKFILL_KINDS and not target.strip()
        if backfilled:
            target = unit['source']
        final_targets[pid] = target
        if unit['required'] and not target.strip():
            issue('error', 'empty_translation', pid, 'required unit has no final processed target')
        elif not unit['required'] and not target.strip() and unit['translate']:
            issue('error', 'optional_untranslated', pid, 'optional unit remains untranslated; completion is blocked')
        if target.strip() and unit['required'] and unit['translate'] and not translation['notes']:
            issue('error', 'translation_notes_missing', pid, 'required translation lacks a concrete decision record')
        source = unit['source']
        if target.strip():
            source_citation_spans = citation_spans(source)
            target_citation_spans = citation_spans(unicodedata.normalize('NFKC', target))
            source_for_numbers = mask_spans(source, source_citation_spans)
            target_for_numbers = mask_spans(unicodedata.normalize('NFKC', target), target_citation_spans)
            source_numbers = Counter(number_norm(match.group(0)) for match in NUMBER.finditer(source_for_numbers))
            target_numbers = Counter(number_norm(match.group(0)) for match in NUMBER.finditer(target_for_numbers))
            for value in sorted(set(source_numbers) | set(target_numbers)):
                expected, actual = source_numbers[value], target_numbers[value]
                ok = expected == actual
                items.append({'pid': pid, 'type': 'number', 'source': value,
                              'source_count': expected, 'target_count': actual,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'number_missing' if actual < expected else 'number_unexpected', pid,
                          f'number multiset mismatch for {value!r}: source={expected}, target={actual}')
            source_comparisons = Counter(comparison_norm(x) for x in COMPARISON.findall(source))
            target_comparisons = Counter(comparison_norm(x) for x in COMPARISON.findall(unicodedata.normalize('NFKC', target)))
            for value in sorted(set(source_comparisons) | set(target_comparisons)):
                expected, actual = source_comparisons[value], target_comparisons[value]
                ok = expected == actual
                items.append({'pid': pid, 'type': 'comparison', 'source': value,
                              'source_count': expected, 'target_count': actual,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'comparison_mismatch', pid,
                          f'comparison/operator {value!r} count differs: source={expected}, target={actual}')
            source_units = Counter(find_units(source))
            target_units = Counter(find_units(unicodedata.normalize('NFKC', target)))
            for value in sorted(set(source_units) | set(target_units)):
                expected, actual = source_units[value], target_units[value]
                ok = expected == actual
                items.append({'pid': pid, 'type': 'unit', 'source': value,
                              'source_count': expected, 'target_count': actual,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'unit_missing' if actual < expected else 'unit_unexpected', pid,
                          f'unit/metric mismatch for {value!r}: source={expected}, target={actual}')
            source_brackets = Counter(citation_bracket_norm(x) for x in CITATION_BRACKET.findall(source))
            normalized_target = unicodedata.normalize('NFKC', target)
            target_brackets = Counter(citation_bracket_norm(x) for x in CITATION_BRACKET.findall(normalized_target))
            for value in sorted(set(source_brackets) | set(target_brackets)):
                expected, actual = source_brackets[value], target_brackets[value]
                ok = expected == actual
                items.append({'pid': pid, 'type': 'citation', 'source': value,
                              'source_count': expected, 'target_count': actual,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'citation_missing', pid, f'numeric citation mismatch for {value!r}')
            for match in CITATION_AUTHOR.finditer(source):
                raw = match.group(0)
                ok = author_citation_present(raw, target)
                items.append({'pid': pid, 'type': 'citation', 'source': raw,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'citation_missing', pid,
                          f'author-year citation {raw!r} must retain author surname(s), year and et al. marker')
            source_xrefs = Counter((kind, number) for _, kind, number, _ in find_xrefs(source))
            target_xrefs = Counter((kind, number) for _, kind, number, _ in find_xrefs(target))
            for key in sorted(set(source_xrefs) | set(target_xrefs)):
                expected, actual = source_xrefs[key], target_xrefs[key]
                ok = expected == actual
                items.append({'pid': pid, 'type': 'xref', 'source': f'{key[0]} {key[1]}',
                              'source_count': expected, 'target_count': actual,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'xref_missing', pid,
                          f'cross-reference type/full-number mismatch for {key[0]} {key[1]}')
            source_formulas = Counter(formula_norm(raw_formula) for raw_formula in find_formulas(source))
            target_formulas = Counter(formula_norm(raw_formula) for raw_formula in find_formulas(target))
            for normalized in sorted(set(source_formulas) | set(target_formulas)):
                expected, actual = source_formulas[normalized], target_formulas[normalized]
                ok = expected == actual
                items.append({'pid': pid, 'type': 'formula', 'source': normalized,
                              'normalized': normalized, 'source_count': expected, 'target_count': actual,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'formula_missing' if actual < expected else 'formula_unexpected', pid,
                          f'formula normalized multiset mismatch for {normalized!r}: source={expected}, target={actual}')
            for term in glossary:
                pattern = r'(?<![\w-])' + re.escape(term['en']).replace(r'\ ', r'\s+') + r'(?![\w-])'
                source_count = len(list(re.finditer(pattern, source, re.I)))
                if not source_count:
                    continue
                target_count = target.count(term['zh'])
                term_occurrences[term['en']] += source_count
                term_units[term['en']].add(pid)
                ok = target_count >= source_count
                items.append({'pid': pid, 'type': 'term', 'source': term['en'], 'target': term['zh'],
                              'source_count': source_count, 'target_count': target_count,
                              'status': 'pass' if ok else 'fail'})
                if not ok:
                    issue('error', 'term_inconsistent', pid,
                          f"locked term {term['en']!r} occurs {source_count} times but {term['zh']!r} occurs {target_count} times")
            if unit['translate'] and unit['kind'] not in BACKFILL_KINDS | {'meta'}:
                detections = []
                for relation, pattern in RELATION_PATTERNS:
                    for match in pattern.finditer(source):
                        # "No. 2" / "No 2" is an enumeration label, not negation.
                        if relation == 'negation' and match.group(0).lower() == 'no' and re.match(
                                r'\s*(?:\.\s*)?\d+\s*(?:号|#)?', source[match.end():], re.I):
                            continue
                        detections.append((relation, match))
                for relation, match in detections:
                    matched = False
                    for review in valid_reviews:
                        if review['pid'] != pid or review['relation'] != relation:
                            continue
                        start, end = review['_occurrence_start'], review['_occurrence_end']
                        if start <= match.start() and match.end() <= end:
                            matched = True
                            break
                    items.append({'pid': pid, 'type': 'relation', 'relation': relation,
                                  'source': match.group(0), 'source_start': match.start(),
                                  'source_end': match.end(), 'status': 'pass' if matched else 'fail'})
                    if not matched:
                        issue('error', 'relation_review_missing', pid,
                              f'{relation} trigger {match.group(0)!r} lacks a specific valid relation review')
            if target_lang.lower().startswith('zh') and unit['translate'] and unit['kind'] not in BACKFILL_KINDS | {'meta'}:
                locked_retained_spans = []
                for term in glossary:
                    if term['en'] != term['zh']:
                        continue
                    retained_pattern = r'(?<![\w-])' + re.escape(term['en']).replace(r'\ ', r'\s+') + r'(?![\w-])'
                    locked_retained_spans.extend(match.span() for match in re.finditer(retained_pattern, target, re.I))
                english_target = mask_spans(target, locked_retained_spans)
                if not CJK.search(target) and english_target.strip():
                    issue('error', 'not_target_language', pid,
                          'every translated title/abstract/heading/body/caption/table/footnote must use the target language; only locked retained names are exempt')
                if ENGLISH_RUN.search(english_target):
                    issue('error', 'english_residual', pid, 'target retains a run of at least six English words')
                source_words = re.findall(r'[A-Za-z]+', source)
                target_words = re.findall(r'[A-Za-z]+', english_target)
                source_word_sequence = ' '.join(word.lower() for word in source_words)
                target_word_sequence = ' '.join(word.lower() for word in target_words)
                if len(source_words) >= 4 and source_word_sequence in target_word_sequence:
                    issue('error', 'english_residual', pid, 'target contains the source English word sequence')
                ratio = len(target) / max(1, len(source.split()))
                if ratio < 0.6:
                    issue('error', 'too_short', pid, f'only {ratio:.2f} target characters per source word')
        back_refs = translation['back_refs']
        if not back_refs:
            target_xrefs = Counter((kind, number) for _, kind, number, _ in find_xrefs(target))
            back_refs = [{'source_ref': raw, 'kept': target_xrefs[(kind, number)] > 0}
                         for _, kind, number, raw in find_xrefs(source)]
        pairs.append({**unit, 'target': target, 'translated': bool(target.strip()),
                      'backfilled': backfilled, 'translation_notes': translation['notes'],
                      'uncertainty': translation['uncertainty'], 'back_refs': back_refs})
        evidence.append({'pid': pid, 'material_id': unit.get('material_id'),
                         'page': unit['page'], 'pages': unit['pages'],
                         'locator': unit['locator'], 'section': unit['section'],
                         'source_block_ids': unit['source_block_ids']})

    # Reviews were initially checked against supplied targets; revalidate against final targets after backfill.
    for review in valid_reviews:
        if review['target_span'] not in final_targets.get(review['pid'], ''):
            issue('error', 'relation_review_target_span_invalid', review['pid'],
                  'review target_span is absent from the final processed target')

    required = [unit for unit in units if unit['required']]
    covered = [unit for unit in required if final_targets.get(unit['pid'], '').strip()]

    def rate(kind):
        rows = [row for row in items if row['type'] == kind]
        return round(sum(row['status'] == 'pass' for row in rows) / len(rows), 4) if rows else None

    coverage = round(len(covered) / len(required), 4) if required else 0.0
    source_scope = audit_source_scope_v3(case, units_doc, units, args.work, issue)

    answer_raw, answer_load = read_json(os.path.join(args.work, 'answers.json'))
    extraction_raw, extraction_load = read_json(os.path.join(args.work, 'extraction.json'))
    if answer_load == 'invalid':
        issue('error', 'answers_invalid_json', None, 'answers.json is invalid JSON')
    if extraction_load == 'invalid':
        issue('error', 'extraction_invalid_json', None, 'extraction.json is invalid JSON')
    answer_records = extract_records(answer_raw, 'answer') if answer_raw is not None else []
    extraction_records = extract_records(extraction_raw, 'extraction') if extraction_raw is not None else []
    if answer_raw is not None and not answer_records:
        issue('error', 'answer_empty', None, 'answers.json is present but contains no answer items')
    if extraction_raw is not None and not extraction_records:
        issue('error', 'extraction_empty', None, 'extraction.json is present but contains no extraction items')
    for index, record in enumerate(answer_records):
        validate_evidence_record(record, 'answer', by_pid, issue, index)
    audit_question_completeness(case, answer_records, issue)
    for index, record in enumerate(extraction_records):
        validate_evidence_record(record, 'extraction', by_pid, issue, index)
    contract_keys = {resolve_name(spec['name']) for spec in specs}
    task_text = str(case.get('task') or '')
    answer_required = ('answer' in contract_keys or bool(input_questions(case)) or
                       bool(re.search(r'\b(?:answer|question|qa)\b|回答|问答', task_text, re.I)))
    extraction_required = 'extraction' in contract_keys or bool(re.search(r'\b(?:extract|extraction|knowledge)\b|提取|抽取', task_text, re.I))
    if answer_required and not answer_records:
        issue('error', 'answer_missing', None, 'task/contract requires non-empty answers with evidence')
    if extraction_required and not extraction_records:
        issue('error', 'extraction_missing', None, 'task/contract requires non-empty extraction with evidence')

    verification = {
        'coverage_rate': coverage, 'required_translated': len(covered), 'required_total': len(required),
        'number_preservation_rate': rate('number'), 'citation_preservation_rate': rate('citation'),
        'xref_preservation_rate': rate('xref'), 'term_consistency_rate': rate('term'),
        'unit_preservation_rate': rate('unit'), 'comparison_preservation_rate': rate('comparison'),
        'formula_preservation_rate': rate('formula'), 'relation_review_rate': rate('relation'),
        'errors': 0, 'warnings': len(warnings), 'verification_items': len(items),
    }
    term_rows = [{**term, 'occurrences': term_occurrences.get(term['en'], 0),
                  'pids': sorted(term_units.get(term['en'], set()))} for term in glossary]
    term_consistency = {
        'consistency_rate': verification['term_consistency_rate'], 'terms_checked': len(glossary),
        'inconsistent_items': [row for row in items if row['type'] == 'term' and row['status'] == 'fail'],
    }
    uncertainties = list(units_doc.get('uncertainties') or []) if isinstance(units_doc, dict) and isinstance(units_doc.get('uncertainties', []), list) else []
    uncertainties += [{'pid': pair['pid'], 'kind': 'translation_uncertainty', 'detail': pair['uncertainty']}
                      for pair in pairs if pair['uncertainty'] and pair['uncertainty'].lower() not in {'低', 'low'}]
    uncertainties += [{'kind': 'not_reported', 'detail': record.get('uncertainty'),
                       'search_scope': record.get('search_scope')}
                      for record in answer_records if isinstance(record, dict) and record.get('status') == 'not_reported']
    translation_text = '\n\n'.join(f"[{pair['pid']}] {pair['target']}" for pair in pairs if pair['target'])
    completed_pids = [pair['pid'] for pair in pairs if pair['target'].strip()]
    missing_pids = [unit['pid'] for unit in required if not final_targets.get(unit['pid'], '').strip()]
    checkpoint = {'completed_pids': completed_pids, 'missing_pids': missing_pids,
                  'next_pid': missing_pids[0] if missing_pids else None}
    content = {
        'translation': {'text': translation_text, 'target_language': target_lang},
        'bilingual_pairs': pairs, 'glossary': term_rows, 'verification': verification,
        'verification_report': {}, 'terminology_consistency': term_consistency,
        'evidence': evidence, 'uncertainties': uncertainties,
        'answer': answer_raw, 'extraction': extraction_raw,
        'summary': {'total_paragraphs': len(pairs),
                    'translated_paragraphs': sum(pair['translated'] for pair in pairs),
                    'backfilled_paragraphs': sum(pair['backfilled'] for pair in pairs),
                    'terminology_count': len(term_rows),
                    'uncertainty_count': len(uncertainties)},
        'case_id': case_id, 'task': case.get('task'),
    }

    def choose_status():
        if any(row['kind'] in FATAL_KINDS for row in errors) or not pairs or not any(pair['translated'] for pair in pairs):
            return 'failed'
        if coverage == 1.0 and not errors and all(row['status'] == 'pass' for row in items):
            return 'success'
        return 'partial'

    status = choose_status()
    content['status'] = status
    content['case_status'] = {'success': 'complete', 'partial': 'partial', 'failed': 'failed'}[status]
    result = {
        'schema': 'paper-translate/result/v2', 'skill_version': SKILL_VERSION,
        'case_id': case_id, 'task': case.get('task'),
        'status': status, 'case_status': content['case_status'], **content,
        'verification_items': items, 'error_log': [], 'source_scope': source_scope,
        'materials': source_scope.get('materials', []),
        'checkpoint': checkpoint,
        'change_log': [
            {'step': 'input', 'detail': f'{len(units)} source units; {len(glossary)} locked terms'},
            {'step': 'verify', 'detail': f'{len(items)} audit rows'},
            {'step': 'assemble', 'detail': 'contract fields mapped by exact names/full aliases only'}],
        'limits': ['Mechanical checks establish declared-scope coverage and token preservation, not complete semantic equivalence.',
                   'Image-only text and complex merged tables require OCR or human review when reported.'],
    }
    mapped, unmapped, status_fields, bindings = [], [], [], []
    for spec in specs:
        name = spec['name']
        key = resolve_name(name)
        produced_value = content.get(key) if key else None
        if key in {'status', 'case_status'}:
            status_fields.append((name, key))
        if produced_value is None:
            unmapped.append(name)
            result[name] = None
            issue('error', 'contract_field_unmapped', name, 'declared field has no exact/full-alias produced mapping')
            mapped.append({'name': name, 'filled': False, 'mapped_to': key,
                           'reason': 'no corresponding produced content; not fabricated'})
            continue
        value, type_ok = adapt_contract_value(key, produced_value, spec['type'], name, issue)
        if not type_ok and key in {'case_id', 'task'}:
            value = produced_value
        result[name] = value
        mapped.append({'name': name, 'filled': type_ok, 'mapped_to': key,
                       'expected_type': spec['type'], 'actual_type': type(value).__name__ if value is not None else 'null'})
        if type_ok:
            bindings.append((name, key, spec['type']))
        elif name not in unmapped:
            unmapped.append(name)
    status = choose_status()
    case_status = {'success': 'complete', 'partial': 'partial', 'failed': 'failed'}[status]
    result['status'] = status
    result['case_status'] = case_status
    content['status'] = status
    content['case_status'] = case_status
    for name, key in status_fields:
        result[name] = status if key == 'status' else case_status
    verification['errors'] = len(errors)
    verification['warnings'] = len(warnings)
    verification_report = {
        'metrics': verification, 'items': items, 'errors': errors, 'warnings': warnings,
        'human_review': [row for row in errors if row['kind'].startswith('relation_review')],
    }
    result['verification_report'] = content['verification_report'] = verification_report
    result['summary']['verification_issues'] = len(errors) + len(warnings)
    if unmapped:
        content['uncertainties'] = list(content['uncertainties']) + [
            {'kind': 'contract_field_unmapped_or_type_error', 'fields': unmapped}]
        result['uncertainties'] = content['uncertainties']
    # Rebind every produced contract alias after final status/report/uncertainty assembly.
    for name, key, expected in bindings:
        value, _ = adapt_contract_value(key, content[key], expected, name, issue)
        result[name] = value
    result['missing_information'] = [{'field': name, 'reason': 'unmapped_or_type_error'} for name in unmapped]
    result['output_contract'] = {'declared_fields': [spec['name'] for spec in specs],
                                 'fields': mapped, 'unmapped_fields': unmapped}
    result['error_log'] = errors + warnings
    result['effort'] = {'assembler_runtime_seconds': round(time.time() - started, 3)}

    os.makedirs(args.out, exist_ok=True)
    atomic_dump(os.path.join(args.out, 'checkpoint.json'), checkpoint)
    atomic_dump(os.path.join(args.out, 'result.json'), result)
    lines = [f'# Bilingual result — {case_id}', '']
    for pair in pairs:
        lines += [f"## {pair['pid']} · {pair['kind']} · {pair['locator']}", '',
                  '**Source** ' + pair['source'], '', '**Target** ' + (pair['target'] or '（未译）'), '',
                  '**Processing** ' + ('backfilled' if pair['backfilled'] else 'translated'), '',
                  '**Translation basis** ' + ('；'.join(pair['translation_notes']) or '（缺失，需补充）'), '']
    with open(os.path.join(args.out, 'bilingual.md'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(lines))
    with open(os.path.join(args.out, 'glossary.csv'), 'w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=['en', 'zh', 'locked', 'note', 'occurrences', 'pids'])
        writer.writeheader()
        for row in term_rows:
            writer.writerow({**row, 'pids': ';'.join(row['pids'])})
    with open(os.path.join(args.out, 'result.md'), 'w', encoding='utf-8') as handle:
        handle.write(f"# Result — {case_id}\n\n- status: {status} / {case_status}\n"
                     f"- coverage: {coverage:.3f}\n- errors / warnings: {len(errors)} / {len(warnings)}\n"
                     f"- unmapped fields: {', '.join(unmapped) or 'none'}\n")
    print(json.dumps({'status': status, 'case_status': case_status, 'coverage': coverage,
                      'errors': len(errors), 'warnings': len(warnings), 'unmapped': unmapped,
                      'result': os.path.join(args.out, 'result.json')}, ensure_ascii=False))
    return 0


def recover_checkpoint(args):
    candidates = [os.path.join(args.out, 'checkpoint.json'), os.path.join(args.work, 'checkpoint.json')]
    for path in candidates:
        value, load = read_json(path)
        if load is not None or not isinstance(value, dict):
            continue
        completed = value.get('completed_pids')
        missing = value.get('missing_pids')
        next_pid = value.get('next_pid')
        if (isinstance(completed, list) and all(isinstance(pid, str) and pid.strip() for pid in completed) and
                isinstance(missing, list) and all(isinstance(pid, str) and pid.strip() for pid in missing) and
                (next_pid is None or isinstance(next_pid, str))):
            return {'completed_pids': list(completed), 'missing_pids': list(missing), 'next_pid': next_pid}
    return {'completed_pids': [], 'missing_pids': [], 'next_pid': None}


def entrypoint():
    parser = argparse.ArgumentParser()
    parser.add_argument('--work', default='/app/work')
    parser.add_argument('--case', default='/input/case.json')
    parser.add_argument('--out', default='/app/output')
    args = parser.parse_args()
    try:
        return main(args)
    except Exception as exc:
        recovery_case, recovery_load = read_json(args.case)
        if recovery_load is not None or not isinstance(recovery_case, dict):
            recovery_case = {}
        recovered_case_id = recovery_case.get('case_id', recovery_case.get('id'))
        if not isinstance(recovered_case_id, str) or not recovered_case_id.strip():
            recovered_case_id = None
        recovered_task = recovery_case.get('task')
        try:
            recovered_specs = contract_specs(recovery_case, lambda *unused: None)
            declared_fields = [spec['name'] for spec in recovered_specs]
        except Exception:
            declared_fields = []
        checkpoint = recover_checkpoint(args)
        failure = {
            'schema': 'paper-translate/result/v2', 'skill_version': SKILL_VERSION,
            'case_id': recovered_case_id, 'task': recovered_task,
            'status': 'failed', 'run_status': 'failed', 'case_status': 'failed',
            'verification': {'coverage_rate': 0.0, 'required_translated': 0, 'required_total': 0,
                             'number_preservation_rate': None, 'citation_preservation_rate': None,
                             'xref_preservation_rate': None, 'term_consistency_rate': None,
                             'unit_preservation_rate': None, 'comparison_preservation_rate': None,
                             'formula_preservation_rate': None, 'relation_review_rate': None,
                             'errors': 1, 'warnings': 0, 'verification_items': 0},
            'verification_items': [],
            'error_log': [{'level': 'error', 'kind': 'runtime_internal_error', 'pid': None,
                           'detail': f'{type(exc).__name__}: {exc}'}],
            'output_contract': {
                'declared_fields': declared_fields,
                'fields': [{'name': name, 'filled': False, 'mapped_to': None,
                            'reason': 'runtime fallback; original contract field left null'} for name in declared_fields],
                'unmapped_fields': list(declared_fields)},
            'checkpoint': checkpoint,
            'uncertainties': [{'kind': 'runtime_internal_error', 'detail': str(exc)}],
            'effort': {'assembler_runtime_seconds': 0.0},
        }
        for name in declared_fields:
            failure[name] = recovered_case_id if name == 'case_id' else recovered_task if name == 'task' else None
        # Contract assembly is finished: status aliases can never overwrite the
        # emergency state with null.  Exact names and all declared aliases agree.
        for name in declared_fields:
            key = resolve_name(name)
            if key == 'status':
                failure[name] = 'failed'
            elif key == 'case_status':
                failure[name] = 'failed'
        failure['status'] = failure['run_status'] = failure['case_status'] = 'failed'
        try:
            atomic_dump(os.path.join(args.out, 'result.json'), failure)
            atomic_dump(os.path.join(args.out, 'checkpoint.json'), failure['checkpoint'])
            print(json.dumps({'status': 'failed', 'case_status': 'failed',
                              'result': os.path.join(args.out, 'result.json')}, ensure_ascii=False))
            return 0
        except Exception as write_exc:
            print(json.dumps({'status': 'failed', 'error': f'unable to write result.json: {write_exc}'},
                             ensure_ascii=False), file=sys.stderr)
            return 1


if __name__ == '__main__':
    sys.exit(entrypoint())
# END PAPER_TRANSLATE_RUNTIME
```