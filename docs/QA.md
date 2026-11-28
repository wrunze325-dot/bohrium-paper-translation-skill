# QA — 核验口径与阈值依据

`verify.py` 只做**能机械判定**的检查。这里写清每条检查的规则、为什么这样定、以及已知误报。
核验通过 ≠ 译文好；核验不通过 = 一定有可以指出的具体缺陷。

---

## 1. 覆盖 coverage

- 规则：`required=true` 的单元必须有非空译文；`translations.json` 里不得出现未知 pid。
- 为什么：长文翻译最常见的失败不是译错，而是漏段/重复段/把两段并成一段。`required` 由 `kind` 决定：
  `title/abstract/heading/body/caption/table`（`formula/footnote/reference/meta` 为可选）。
- 已知边界：`body` 中被判定为 `fragment`（原文以大写以外字符开头、疑似被版式截断的残句）的单元
  不计入 `required`，避免把版式缺陷算成译者漏译；它们仍会出现在结果与 `human_review` 里。

## 2. 数字与单位 number preservation

- 规则：源文中每个数字 token（含 `%`、‰、量纲、科学计数、范围）在译文中出现即算保留。
  比较前做**表面归一化**：`1,000`≡`1000`、`−`≡`-`、`–`≡`-`、单位前的空格可省、`°C`≡`°`+`C`。
- 级别：大数/小数/百分数/带单位 → `error`；1–2 位纯整数 → `warning`（章节号、枚举号容易误报）。
- 已知误报：`Table 3)` 这类括号被 xref 正则吞进 token 的边界情况（已在 1.0 中改为只取编号）；
  文本中作为列表序号的 `1.`、`2.` 可能被当数字，故降为 warning。
- 反方向：译文里出现原文没有的 ≥3 位数字 → `number_not_in_source`（warning），防止幻觉数据。

## 3. 文献引用 citation preservation

- 规则：`[12]`、`[3,5]`、`[3–5]`、`(Author et al., 2017)`、`(Author and Other, 2019)` 必须原样出现（归一化空格与破折号）。
- 为什么：改写引用等于篡改学术归属，必须零容忍 → `error`。
- 注意：`[12]` 被译成 `［12］`（全角括号）目前**会**被判失败——这是有意保守：全角括号在检索/回溯时不一致。

## 4. 交叉引用 xref preservation

- 规则：`Fig. 2`、`Table 3`、`Eq. (4)`、`Section 3.2`、`Appendix A` 的编号必须在译文中出现；
  同时译文中应出现 `图/表/式/章节/附录` 之类的标签（缺失 → `xref_label_missing` warning）。
- 为什么：编号必须保留（读者要能翻回原文），标签应译成目标语言（中文读者要能读懂）。
- 已知误报：`et al.` 里的小数点不影响；`Figure 2A` 的字母后缀要求原样带出。

## 5. 公式 formula preservation

- 规则：`kind=formula` 的展示公式必须原样再现（含编号）；行内公式（`N = 6`、`x^{2}`、`dmodel = 512`）
  变体判 `warning`。
- 为什么：公式被"翻译"成中文描述是最隐蔽的失真，展示公式必须零改写。
- 已知误报：行内识别会把少量非公式的 `A = B` 结构当公式（如 `LayerNorm(x + Sublayer(x))`），
  因此行内只给 warning。

## 6. 术语一致 term consistency

- 规则：对 `glossary.json` 里每个 `locked:true` 的 `{en, zh}`，在**每一段**包含 `en`（大小写不敏感、
  词边界匹配、空格宽松）的译文中必须出现完全相同的 `zh`。
- 为什么：术语漂移是 LLM 翻译最普遍的问题（同一篇里 encoder/编码器/编码单元混用），
  只有"逐段回查同一字符串"能把它钉死。
- 统计口径：只统计**已翻译**单元的术语出现（未译是覆盖问题，不算术语不一致）。
- 已知边界：同义改述（"编码器层"含"编码器"）会通过——这是刻意的，子串匹配优先保证不漏；
  反向的全篇变体检测（同一 `en` 在不同段用了不同中文）由逐段检查间接覆盖。

## 7. 否定与限定 negation

- 规则：源文出现 `not/no/never/none/neither/nor/cannot/without/except/only/fail/absence/lack/unable/unless`
  之一，而译文不含任何 `不/无/未/非/没/否/仅/只/除/缺/禁/免` 或 `并非/没有/无法/不得/不能` → warning。
- 为什么：否定被抹掉是"读起来通顺但结论相反"的严重错误；但中文否定形式太多，机械判定只能给 warning
  并转人工，不能自动判错。
- 已知局限：双重否定、反问、隐含否定（"hardly"）不在词表内，需要人工看 `human_review`。

## 8. 漏译/超译长度比

- 规则：`中文字符数 / 源英文词数`。经验区间 0.6–4.0（英译中通常 0.9–1.6）。低于 0.6 → `error`，高于 4.0 → warning。
- 为什么：低于 0.6 基本意味着整句/整段被压缩成大意，这违反"翻译不是改写"。
- 已知边界：纯公式段、表格段会偏短，已由 `prose_chars` 与 `word_count` 门槛排除；
  列表型段落偏长可到 4 以上，只给 warning。

## 9. 未译残留 untranslated run

- 规则：译文（去掉 protected token 后）出现 ≥4 个连续拉丁词 → warning。
- 为什么：整句没译、或只译了半句是常见缺陷；但专有名词、方法名、引用标题会合法保留，所以只提醒。

## 10. 结构与状态

- `result.json.output_contract.fields[].filled=false` / `unmapped_fields` 非空 → `case_status=partial`。
  这是**契约层**的诚实：宁可报缺，不填幻觉内容。
- `status` 由覆盖与核验决定：无任何译文 `failed`；有译文且核验通过 `ok`；否则 `partial`。

## 阈值调整纪律

任何阈值改动必须：① 在 `docs/QA.md` 写下理由；② 跑 `scripts/selftest.py` 保持 23/23；
③ 在 `docs/SELFTEST.md` 更新数字。否则下一任维护者无法判断改动是改进还是掩盖。
