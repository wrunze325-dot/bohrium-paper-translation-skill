---
name: paper-translate-audited
description: "将科研论文翻译成可逐段复核的双语结果，并实际运行内嵌核验程序检查源范围、漏段、数字单位、公式、引用、交叉引用、术语、关系复核和问答证据。用于文献翻译、论文翻译、长文分段翻译、术语一致、双语对照、译文核验、translate this paper、bilingual translation；不用于只摘要、审稿或文学润色。"
---

# paper-translate-audited：单文件、可执行核验的科研文献翻译

本 Skill 交付可回查的逐段译文，而不是只给大意。所有规则与确定性核验器均内嵌于当前文件；Agent 必须提取并实际运行核验器。机械通过不代替语义判断，任何审计 `fail`、硬错误、合同降级或高风险关系未复核都不得写成 `success/complete`。

## 1. 运行契约与完成标准

1. 先读 `/input/case.json`、`/input/task.md` 和实际材料。记录非空 `case_id`、原始 `task`、全部 `output_contract` 字段及目标语言；不得依据文件名或领域标签补造论文内容。
2. 输入在 `/input`，中间文件在 `/app/work`，最终文件在 `/app/output`。最终必须有合法 JSON 的 `/app/output/result.json`，含原 `case_id/task`、原始合同要求的每个字段、运行状态、证据、不确定性和变更记录；正常与应急结果均写 `skill_version: "v2.1-redblue-r2"`。
3. 900 秒与 64 次模型请求内先落盘部分结果，再按原文顺序补全。不得删除难译段落或只译自报子集来制造覆盖率。
4. 每个内容段必须有稳定且唯一的 `pid`、原文和真实定位（已有页码、bbox、行号或文本块号）。运行时不会为缺失定位虚构 `p.1`。除 `meta` 外任何 unit 都不得用 `required:false` 排除交付；`title/abstract/heading/body/caption/table/footnote` 一律禁止 `translate:false`；脚注默认必译。任何 `optional_untranslated` 都是阻断完成的错误。
5. 参考文献条目与纯公式在没有译文时原样回填，并标记 `backfilled:true`；覆盖率按回填后的最终处理结果计算。原样回填不代表正文或脚注可以省略。
6. 每个实际翻译的必译段至少有一条具体 `translation_notes`；无特殊处理时写“按原文语序直译，无术语或结构调整”。
7. 若任务或合同要求问答/提取，另写 `answers.json`/`extraction.json`。每项必须有有效 `pid`、与该段一致的 `locator` 和可在该段原文中回查的 `quote`。`not_reported` 可以保留，但必须给出 `search_scope`、证据和不确定性。
8. 只有最终必译覆盖率为 1、硬错误为 0、所有审计项通过、合同字段均已映射且类型符合、高风险关系均有有效复核时才可 `success/complete`。其他情形为 `partial`；必需输入缺失/损坏或没有可交付内容时为 `failed`。所有异常均尽力原子写 `result.json`，不输出裸 traceback。

## 2. 执行流程与中间文件

### 第一步：从真实材料建立 `units.json`

使用环境已有 PDF 工具读取文字层，例如：

```bash
find /input -maxdepth 3 -type f -print
pdftotext -layout /input/实际论文.pdf /app/work/source_layout.txt
```

也可用 `pymupdf`、`pdfplumber` 或平台 PDF 工具获得页码、bbox 和文本块。双栏论文按栏分带并恢复阅读顺序；跨页/跨栏断段合并时在 `pages`、`merge_note` 中保留全部位置。扫描件先使用可用 OCR；无法恢复时明确报告，不猜测。

```json
{
  "raw_source_text": "Original title\n\nThe complete source paragraph.",
  "materials": [{"path": "/input/paper.pdf", "pages": 1}],
  "units": [
    {"pid": "U0001", "kind": "title", "section": "", "page": 1,
     "pages": [1], "locator": "p.1 bbox=[10,20,300,45]",
     "source": "Original title", "source_block_ids": ["B001"]},
    {"pid": "U0002", "kind": "body", "section": "Results", "page": 1,
     "pages": [1], "locator": "p.1 bbox=[10,60,300,120]",
     "source": "The complete source paragraph.", "source_block_ids": ["B001"]}
  ]
}
```

`kind` 使用 `title/abstract/heading/body/caption/table/formula/footnote/reference/meta`。除 `meta` 外默认纳入交付；`reference/formula/meta` 默认不翻译，其中参考文献和纯公式无译文时回填。表格至少包含题注、全部表头和单元格文本。

**源范围对账：**Agent 必须保存本次声称处理材料的完整 `units_doc.raw_source_text` 和/或 `/app/work/source_blocks.json`；这是强制证据要求，不是可省略的优化。只要 `case` 或 `units_doc` 声明了科研 `materials`，至少一种证据必须经程序验证，否则报 `source_scope_unverified`，即使译文其他项目通过也不能完成。无 source blocks 时，所有 `units.source` 按顺序规范化拼接后必须完整覆盖 `raw_source_text`，不能仅保存已选段。若一个源块拆成多个 PID，可在每个 unit 写 `source_block_ids`，并提供 source blocks：

```json
{"blocks": [
  {"block_id": "B001", "text": "Original title\n\nThe complete source paragraph.",
   "pages": [1]},
  {"block_id": "B002", "text": "Publisher running header", "pages": [2],
   "excluded": true, "exclusion_reason": "仅重复页眉，无论文内容"}
]}
```

`block_id` 必须唯一；每个非 `meta` unit 最多归属一个纳入块，禁止同一 PID 跨块重复记账。纳入块的全部关联 unit 按顺序覆盖块文本，且块 `pages` 必须与关联 unit 的 `pages` 并集完全一致；排除块必须给具体 `exclusion_reason`，不得关联 unit。同时提供 raw text 与 blocks 时，先验证全部纳入块和排除块按顺序完整覆盖 raw text，再验证纳入块与 units；合法排除的页眉等文本不要求 units 覆盖。若 `case.materials` 声明的 PDF 页数大于 units 覆盖页数，需用 source blocks 的页码覆盖与排除原因说明其余页面，否则报 `source_scope_unverified`。

### 第二步：建立并锁定 `glossary.json`

优先采用输入提供的术语表，不能擅改给定译名。否则选取承担概念角色或容易漂移的术语。一条原文术语只锁定一个目标译名；人名、机构、仪器型号和专名可保留原文。

```json
{"terms": [{"en": "attention mechanism", "zh": "注意力机制", "locked": true},
           {"en": "Transformer", "zh": "Transformer", "locked": true, "note": "专名不译"}]}
```

术语按每段实际出现次数核验；同段出现两次只译一次会失败。非法 JSON 或非法条目是错误，不会被当成空术语表。

### 第三步：逐批翻译并保存 `translations.json`

按 `pid` 顺序处理，每批约 8–12 段或 1200–2500 源词。数字按多重集合保留；SI/常用科研单位及其中文别名按规范单位比较（如 `ms`=`毫秒`、`s`=`秒`、`Pa`=`帕`、`V`=`伏`），不同单位不得互换；比较符不得改值或漏失。源、译公式分别规范化后按多重集合比较，新增、扩展或删减公式均失败。`Fig. 2`、`Table 3`、`Eq. (4)` 分别译为“图 2”“表 3”“式 (4)”，标签类型与完整编号均不变；支持 `Figures/Figs/Tables/Equations/Eqs/Sections/Appendices` 的复数后续编号及 `Appendix A` 等独立字母编号。数值引用可等价调整空白和连字符，如 `[1, 2]`→`[1,2]`、`[1–3]`→`[1-3]`；作者—年份引用保留原作者姓氏和年份，`et al.` 可译为“等”。

```json
{"translations": [
  {"pid": "U0002", "translation": "完整的源段落。",
   "notes": ["按原文直译；数字、单位和引用原样保留"],
   "uncertainty": "低", "back_refs": []}
]}
```

也接受 `{"U0002": "译文"}` 的输入形式，但它没有译法依据，不能达到 `complete`。每批结束立即保存并重跑核验。

### 第四步：为高风险关系写具体复核记录

否定、限定、条件、因果和让步等关系必须在 `/app/work/relation_reviews.json` 中逐段复核。`relation` 使用 `negation/restriction/conditional/causal/concession`；`pid`、`relation` 必须先验证为非空字符串。`source_span` 和 `target_span` 必须分别是该 PID 原文与最终译文的真实非空子串，且源 span 覆盖对应触发词。ASCII 与 Unicode 的 `n't`/`n’t` 收缩否定均纳入检测。显式否定源 span 的 pass 记录，其 target span 还必须含合理否定表达（如“不/未/没有/并未”或 `not/no/n't/n’t`），不能用“提高了准确率”之类肯定表述通过。只有 `reviewed:true`、`verdict:"pass"` 的具体记录才能解除该项阻塞。

```json
{"reviews": [
  {"pid": "U0002", "relation": "negation",
   "source_span": "does not improve accuracy",
   "target_span": "并未提高准确率",
   "reviewed": true, "verdict": "pass",
   "note": "已核对否定对象与谓语"}
]}
```

自检或生成一条虚构记录并不等于复核；Agent 必须实际对照两侧 span。大段英文残留、过短译文、缺 notes 和术语次数不符均为错误；英文残留检查前会 mask `en==zh` 的锁定原文保留术语，因此机构等专名可合法保留，普通英文段落仍不能借此绕过。

### 第五步：为问答/提取保留可回查证据

普通答案示例：

```json
{"answers": [{"answer": "准确率为 28.4 BLEU。", "pid": "U0002",
  "locator": "p.1 bbox=[10,60,300,120]", "quote": "accuracy was 28.4 BLEU"}]}
```

合法未报告示例（quote 用来证明所检索的材料范围，而不是编造未报告结论）：

```json
{"answers": [{"answer": "not_reported", "status": "not_reported",
  "pid": "U0002", "locator": "p.1 bbox=[10,60,300,120]",
  "quote": "The complete source paragraph.",
  "search_scope": "已检索全文 U0001–U0002 的结果、表格与补充材料",
  "uncertainty": "材料未报告该指标，不能推断数值"}]}
```

`extraction.json` 使用同样的证据规则。`not_reported.search_scope` 若用列表，每个元素都必须是具体非空字符串；空字符串不能充当检索范围。extraction 除 `status/search_scope/uncertainty/pid/locator/quote/evidence` 等元数据外，至少要有一个非空业务字段。任务或合同要求答案却缺失、为空、无证据或证据不能回查时不得完成。

### 第六步：提取并实际运行内嵌程序

```bash
python3 - <<'PY'
from pathlib import Path
skill = Path('/skills/weekly-skill/SKILL.md').read_text(encoding='utf-8')
start = skill.rindex('# BEGIN PAPER_TRANSLATE_RUNTIME')
end = skill.index('# END PAPER_TRANSLATE_RUNTIME', start)
Path('/app/work/paper_translate_runtime.py').write_text(
    skill[start:end], encoding='utf-8')
PY
python3 /app/work/paper_translate_runtime.py \
  --work /app/work --case /input/case.json --out /app/output
```

程序退出码 0 只表示已尽力生成结果，不代表内容完整。必须查看 `verification.errors`、`verification_items`、`coverage_rate`、`case_status`、`source_scope` 和 `output_contract.unmapped_fields`。

### 第七步：按错误定位修复并重跑

优先修复必需输入、重复/未知 PID、源范围、空译文，再修复数字/单位/比较符、公式、引用、交叉引用、术语、英文残留、notes、关系复核和问答证据。只改对应 PID，不重写整篇。无检查项的 preservation/review rate 为 `null`，不是虚假的 1。

收工时检查：

- `result.json.case_id/task` 与输入一致，合同字段全部存在且类型正确；无法映射的字段为 `null` 且状态降级；
- `translation` 在合同声明 `type:string` 时是真正字符串；`status/run_status` 与 `case_status` 按各自状态域最终一致；
- `bilingual_pairs` 的每个必译段有最终译文、真实定位与译法依据，回填段有明确标记；
- `checkpoint.json` 和 `result.checkpoint` 含 `completed_pids/missing_pids/next_pid`；
- `bilingual.md`、`glossary.csv`、`result.md` 与 JSON 同步生成；`effort` 仅报告 `assembler_runtime_seconds`，不冒充全流程耗时。

## 3. 异常与边界

缺失与非法 JSON 分别报告；顶层 case 必须是对象，units 可使用 `{"units":[...]}` 或遗留列表形式，但内容和 PID 必须合法。复杂合并单元格、正文绕图、竖排、图内文字和 OCR 低置信度可能需要人工处理。机械核验能证明所声明范围的覆盖与标记保真，不能证明完整语义等价；高风险复核记录仍依赖真实人工/Agent 对照。若 Python 不可用，仍须手工生成同样的 `result.json`，状态降为 `partial`，注明“内嵌程序未运行”。

## 4. 最小示例（合成输入，不是赛题答案）

输入 `The attention mechanism achieves 28.4 BLEU [12].`，建立带真实 locator 的 U0001，锁定 `attention mechanism → 注意力机制`，译为“该注意力机制取得了 28.4 BLEU [12]。”，notes 写“采用锁定术语；数值、单位与引用标记原样保留”。该段数字、单位、引用和术语审计应通过。此例只演示接口，不代表正式案例成绩。

## 5. 本地验证与版本

本次从本文件实际提取并编译运行时后，合成回归共 73 组：第一轮红队 20 组、蓝队 13 组、额外合法正例 7 组、补充边界断言 10 组，以及第二轮新增攻击 15 组、合法正例与控制 8 组。第二轮新增用例覆盖内容标志绕过、未验证 source scope、跨块重复记账、公式扩展、ASCII/Unicode `n't`、假否定复核、空检索范围、空提取、单位替换、复数/字母交叉引用、非法 review PID，并验证锁定专名、`ms→毫秒`、正确收缩否定复核、`Figures 2 and 3`、`Appendix A`、raw source 加合法排除块和小写 `study (2020)`。所有声明材料的第二轮合法样例均提供程序验证通过的 raw/source blocks；合法空格/连字符引用、作者—年份引用、纯公式/参考文献回填、证据充分的 `not_reported`、source block 正常合并与有理排除均通过。攻击与未复核高风险样例均降级，合法控制保持成功，`runtime_internal_error=0`。这些结果只证明合成样本上的程序行为，不代表正式赛题成绩。

版本：v2.1-redblue-r2（2026-12-01）。

## 6. 内嵌运行时

```python
# BEGIN PAPER_TRANSLATE_RUNTIME
import argparse
import csv
import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict

SKILL_VERSION = 'v2.1-redblue-r2'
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
UNIT = re.compile(
    r'(?<![A-Za-z_])(?:mg/kg|ug/kg|µg/kg|μg/kg|毫秒|毫秒级|帕斯卡|伏特|安培|瓦特|焦耳|牛顿|开尔文|'
    r'摄氏度|千克|公斤|毫克|微克|毫升|微升|千米|公里|厘米|毫米|纳米|赫兹|分钟|小时|'
    r'mM|µM|μM|uM|ms|us|µs|μs|ns|kg|mg|ug|µg|μg|ng|mL|µL|μL|uL|'
    r'kHz|MHz|GHz|Hz|km|cm|mm|nm|Pa|BLEU|ROUGE|F1|mol|molar|min|day|days|'
    r'h|s|g|L|m|K|V|A|W|J|N|°C|℃|%|％|帕|伏|安|瓦|焦|牛|开|秒|米|克|升|天|日)(?![A-Za-z0-9_])')
NEGATION_TARGET = re.compile(
    r"(?:不|未|没|无|非|莫|勿|否|毫无|绝不|\b(?:not|no|never|none|neither|nor|cannot|without|"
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
    'bilingual_pairs': {'bilingual_pairs', 'bilingual_paragraphs', 'paragraphs', 'alignment', 'segments', '双语对照'},
    'glossary': {'glossary', 'terms', 'terminology', 'term_table', '术语表'},
    'verification': {'verification', 'stats', 'metrics', 'quality_metrics', '核验指标'},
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


def as_notes(value):
    if isinstance(value, list):
        return [str(x) for x in value if str(x).strip()]
    if isinstance(value, str) and value.strip():
        return [value]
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
        '摄氏度': '°C', '赫兹': 'Hz', '天': 'day', '日': 'day', 'days': 'day',
    }
    return aliases.get(value, value)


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
        block_ids = row.get('source_block_ids', [])
        if not isinstance(block_ids, list) or any(not isinstance(x, str) or not x.strip() for x in block_ids):
            issue('error', 'source_block_ids_invalid', pid, 'source_block_ids must be a list of non-empty strings')
            block_ids = []
        out.append({
            'pid': pid, 'kind': kind, 'section': str(row.get('section') or ''),
            'page': page, 'pages': pages, 'locator': locator, 'source': source,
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
        if notes_value is not None and not isinstance(notes_value, (list, str)):
            issue('error', 'translation_notes_invalid', pid, 'notes must be a string or list')
        back_refs = data.get('back_refs', [])
        if not isinstance(back_refs, list):
            issue('error', 'back_refs_invalid', pid, 'back_refs must be a list')
            back_refs = []
        out[pid] = {
            'text': text, 'notes': as_notes(notes_value),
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
    declared = contract.get('fields')
    property_map = {}
    if declared is None and 'properties' in contract:
        properties = contract.get('properties')
        if not isinstance(properties, dict):
            issue('error', 'contract_invalid', None, 'output_contract.properties must be an object')
            return []
        declared = list(properties)
        property_map = {name: value for name, value in properties.items() if isinstance(value, dict)}
    if declared is None and isinstance(contract.get('required'), list):
        declared = contract['required']
    if declared is None:
        declared = [key for key in contract if key not in {'description', 'type', 'additionalProperties', 'properties'}]
    if isinstance(declared, dict):
        property_map = {key: value for key, value in declared.items() if isinstance(value, dict)}
        declared = list(declared)
    if not isinstance(declared, list):
        issue('error', 'contract_invalid', None, 'declared contract fields must be a list or object')
        return []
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

    if not_reported:
        scope = record.get('search_scope')
        if not ((isinstance(scope, str) and scope.strip()) or
                (isinstance(scope, list) and scope and all(isinstance(item, str) and item.strip() for item in scope))):
            issue('error', 'not_reported_scope_missing', record.get('pid'),
                  f'{label} needs a concrete search_scope; every list item must be a non-empty string')
        evidence = record.get('evidence')
        if evidence is not None:
            if not isinstance(evidence, list) or not evidence:
                issue('error', 'not_reported_evidence_missing', record.get('pid'), f'{label} evidence must be non-empty')
            else:
                for sub_index, item in enumerate(evidence):
                    check_evidence(item if isinstance(item, dict) else {}, f'.evidence[{sub_index}]')
        else:
            check_evidence(record, '')
        if not record.get('uncertainty'):
            issue('error', 'not_reported_uncertainty_missing', record.get('pid'), f'{label} needs explicit uncertainty')
    else:
        check_evidence(record, '')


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
        units_doc = {}
    elif units_load == 'invalid':
        issue('error', 'units_invalid_json', None, 'required units.json is invalid JSON')
        units_doc = {}
    units = normalize_units(units_doc, issue) if units_doc is not None else []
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
        if relation == 'negation' and isinstance(source_span, str) and isinstance(target_span, str):
            source_negated = any(name == 'negation' and pattern.search(source_span)
                                 for name, pattern in RELATION_PATTERNS)
            if source_negated and not NEGATION_TARGET.search(target_span):
                issue('error', 'relation_review_target_negation_missing', pid if isinstance(pid, str) else None,
                      f'{label} target_span lacks a reasonable negation for the explicit negative source_span')
                valid = False
        if valid:
            valid_reviews.append(review)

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
            source_units = Counter(unit_norm(x) for x in UNIT.findall(source))
            target_units = Counter(unit_norm(x) for x in UNIT.findall(unicodedata.normalize('NFKC', target)))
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
                        detections.append((relation, match))
                for relation, match in detections:
                    matched = False
                    for review in valid_reviews:
                        if review['pid'] != pid or review['relation'] != relation:
                            continue
                        review_span = review['source_span']
                        span_starts = [found.start() for found in re.finditer(re.escape(review_span), source)]
                        if any(start <= match.start() and match.end() <= start + len(review_span)
                               for start in span_starts):
                            matched = True
                            break
                    items.append({'pid': pid, 'type': 'relation', 'relation': relation,
                                  'source': match.group(0), 'status': 'pass' if matched else 'fail'})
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
                if len(source.split()) >= 8 and not CJK.search(target):
                    issue('error', 'not_target_language', pid, 'Chinese target contains no CJK text')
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
        evidence.append({'pid': pid, 'page': unit['page'], 'pages': unit['pages'],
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
    source_scope = audit_source_scope(case, units_doc, units, args.work, issue)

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
    for index, record in enumerate(extraction_records):
        validate_evidence_record(record, 'extraction', by_pid, issue, index)
    contract_keys = {resolve_name(spec['name']) for spec in specs}
    task_text = str(case.get('task') or '')
    answer_required = 'answer' in contract_keys or bool(re.search(r'\b(?:answer|question|qa)\b|回答|问答', task_text, re.I))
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
        'materials': units_doc.get('materials', units_doc.get('material', case.get('materials', []))) if isinstance(units_doc, dict) else case.get('materials', []),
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
            'status': 'failed', 'case_status': 'failed',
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
