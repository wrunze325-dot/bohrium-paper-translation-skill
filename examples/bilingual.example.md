# Bilingual alignment — example-001

- source: `work/example/source.md` (1 pages, backend text)
- target language: zh
- units: 10 (translated: 10)

Every unit keeps the id, page span and bbox locator it was extracted from, so the
translation can be walked back to the exact paragraph of the PDF. Units that were
merged across a page or column break list all pages they span.

## U0001 · title · p.1
`text line 1`

**EN** A Sample Two-Paragraph Note on Attention-Based Reading

**ZH** # 关于基于注意力的阅读的两段式示例说明

## U0002 · body · p.1
`text line 3`

**EN** This file is a **self-test sample**, not a challenge case and not a paper. It exists so `scripts/selftest.py` can run the whole pipeline (extract -> glossary -> verify -> assemble) without a PDF and without calling a model. Its numbers, citations and formulas are deliberately chosen to exercise the checks.

**ZH** 本文件是一个**自测样本**，不是赛题案例，也不是论文。它存在的目的是让 `scripts/selftest.py` 在没有 PDF、也不调用模型的情况下跑通整条流水线（抽取 → 术语表 → 核验 → 组装）。其中的数字、引用与公式都是为触发检查项而特意选择的。

## U0003 · heading · p.1 · Introduction
`text line 8`

**EN** 1 Introduction

**ZH** 1 引言

## U0004 · body · p.1 · Introduction
`text line 10`

**EN** Reading a scientific paper requires that terminology, numbers and citations survive translation. We built a small pipeline that locks one Chinese name per English term. In our test set the pipeline preserved 41 of 41 numbers and 9 of 9 citation markers, while a plain paragraph-by-paragraph translation preserved only 33 of 41 numbers.

**ZH** 阅读科学论文时，术语、数字与引用必须在翻译后仍然保留。我们构建了一个小型流水线，为每个英文术语锁定唯一的中文名称。在测试集中，该流水线保留了 41 个数字中的 41 个以及 9 个引用标记中的 9 个，而逐段直译只保留了 41 个数字中的 33 个。

## U0005 · heading · p.1 · Introduction › Method
`text line 15`

**EN** 2 Method

**ZH** 2 方法

## U0006 · body · p.1 · Introduction › Method
`text line 17`

**EN** The pipeline splits the source into paragraph units at layout boundaries. A paragraph that is interrupted by a page break is merged back into one unit, and the unit records every page it spans (see Figure 2 and Table 3). We measured a locked-term consistency rate of 0.97 at a tolerance of 0.05, using Eq. (4) below:

**ZH** 流水线在版面边界处把原文切分为段落单元。被分页打断的段落会合并回同一个单元，该单元记录它跨越的每一页（见图 2 和表 3）。我们以 0.05 的容差测得锁定术语一致率为 0.97，使用下方式 (4)：

## U0007 · body · p.1 · Introduction › Method
`text line 22`

**EN** R = N_correct / N_total    (4)

**ZH** R = N_correct / N_total    (4)

## U0008 · body · p.1 · Introduction › Method
`text line 24`

**EN** The merged units keep a locator `p.page col=... bbox=[...]`, so a reviewer can walk from any translated sentence back to its exact position on the page.

**ZH** 合并后的单元保留定位串 `p.page col=... bbox=[...]`，因此审阅者可以从任何一句译文回到它在页面上的确切位置。

## U0009 · heading · p.1 · Introduction › Results
`text line 27`

**EN** 3 Results

**ZH** 3 结果

## U0010 · body · p.1 · Introduction › Results
`text line 29`

**EN** We compared the pipeline against a baseline translator that was given no term table and no paragraph ids. On the same three papers the baseline lost 8 of 41 numbers and changed the restricted term "binding affinity" in 5 of 7 occurrences, whereas the pipeline lost none. We did not measure literary quality, and we did not test scanned PDFs in this run.

**ZH** 我们把该流水线与一个未给定术语表、也没有段落编号的基线翻译器作了比较。在同样的三篇论文上，基线丢失了 41 个数字中的 8 个，并把受限术语 "binding affinity"（结合亲和力）在 7 次出现中的 5 次改成了不同说法，而流水线一个也没有丢。我们没有测量文学质量，本次运行也没有测试扫描版 PDF。
