# A Sample Two-Paragraph Note on Attention-Based Reading

This file is a **self-test sample**, not a challenge case and not a paper. It exists
so `scripts/selftest.py` can run the whole pipeline (extract -> glossary -> verify ->
assemble) without a PDF and without calling a model. Its numbers, citations and
formulas are deliberately chosen to exercise the checks.

## 1 Introduction

Reading a scientific paper requires that terminology, numbers and citations survive
translation. We built a small pipeline that locks one Chinese name per English term.
In our test set the pipeline preserved 41 of 41 numbers and 9 of 9 citation markers,
while a plain paragraph-by-paragraph translation preserved only 33 of 41 numbers.

## 2 Method

The pipeline splits the source into paragraph units at layout boundaries. A paragraph
that is interrupted by a page break is merged back into one unit, and the unit records
every page it spans (see Figure 2 and Table 3). We measured a locked-term consistency
rate of 0.97 at a tolerance of 0.05, using Eq. (4) below:

    R = N_correct / N_total    (4)

The merged units keep a locator `p.page col=... bbox=[...]`, so a reviewer can walk
from any translated sentence back to its exact position on the page.

## 3 Results

We compared the pipeline against a baseline translator that was given no term table and
no paragraph ids. On the same three papers the baseline lost 8 of 41 numbers and changed
the restricted term "binding affinity" in 5 of 7 occurrences, whereas the pipeline lost
none. We did not measure literary quality, and we did not test scanned PDFs in this run.
