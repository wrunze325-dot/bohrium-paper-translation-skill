# examples — 最小调用示例（全部标注为示例）

本目录**只放输入示例**，不放任何结果文件：提交契约明确要求"不要提交预先写好的答案或正式测试输出"，
所以完整结果请自己跑出来，不要把示例结果当成案例答案。

| 文件 | 说明 |
|---|---|
| `sample_source.md` | 合成的短文本样本（不是论文），用于在无 PDF、无模型的情况下跑通链路 |
| `case.example.json` | 最小 `case.json`：`case_id` + `language` + `task` + `output_contract.fields` |

## 怎么跑

```bash
SKILL_DIR=/path/to/paper-translate
WORK=/tmp/demo; mkdir -p "$WORK"
python3 "$SKILL_DIR/scripts/extract.py" --text "$SKILL_DIR/examples/sample_source.md" \
        --case "$SKILL_DIR/examples/case.example.json" --out "$WORK"
python3 "$SKILL_DIR/scripts/glossary.py" --work "$WORK"
# 按 SKILL.md 第 5 节格式写 $WORK/glossary.json 与 $WORK/translations.json
python3 "$SKILL_DIR/scripts/verify.py"   --work "$WORK"
python3 "$SKILL_DIR/scripts/assemble.py" --work "$WORK" \
        --case "$SKILL_DIR/examples/case.example.json" --out "$WORK/out"
```

## 示意输出（示例，截断）

```json
{"case_id": "example-001", "status": "ok", "case_status": "complete",
 "translation": {"text": "[U0003] 1 引言\n\n[U0004] 阅读科学论文时……", "target_language": "zh"},
 "bilingual_pairs": [{"pid": "U0004", "kind": "body", "pages": [1],
                      "locator": "p.1 col=full bbox=[…]",
                      "source": "Reading a scientific paper requires…",
                      "target": "阅读科学论文时……",
                      "translation_notes": ["术语按锁定表"]}],
 "verification": {"coverage_rate": 1.0, "number_preservation_rate": 1.0,
                  "term_consistency_rate": 1.0, "errors": 0},
 "verification_items": [{"pid": "U0004", "type": "number", "source": "41",
                         "status": "pass", "target_excerpt": "41 个数字中的 41 个"}]}
```
