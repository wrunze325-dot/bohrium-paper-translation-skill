# examples — 最小调用示例（全部标注为示例）

这些文件只用于说明接口与完整使用流程，**不是任何正式案例的结果**，也不包含赛题固定案例的答案。

| 文件 | 说明 |
|---|---|
| `sample_source.md` | 合成的短文本样本（不是论文），用于在无 PDF、无模型的情况下跑通链路 |
| `case.example.json` | 最小 `case.json`：`case_id` + `language` + `task` + `output_contract.fields` |
| `translations.example.json` | 逐段译文的最小格式（`pid -> 译文`），对应 `sample_source.md` 的 10 个单元 |
| `glossary.example.json` | 锁定术语表的最小格式（`en -> zh`，`locked: true`） |
| `result.example.json` | 上述输入跑完整流程得到的 `result.json`（示例输出，可直接对照字段） |
| `bilingual.example.md` | 同一次运行产出的段落级双语对照件 |
| `comparison.example.json` | `compare.py` 的输出格式（基线 vs Skill 的指标差值） |

## 复现这组示例

```bash
SKILL_DIR=/path/to/paper-translate
WORK=/tmp/demo; mkdir -p "$WORK"

python3 "$SKILL_DIR/scripts/extract.py" --text "$SKILL_DIR/examples/sample_source.md" \
        --case "$SKILL_DIR/examples/case.example.json" --out "$WORK"
cp "$SKILL_DIR/examples/translations.example.json" "$WORK/translations.json"
cp "$SKILL_DIR/examples/glossary.example.json"     "$WORK/glossary.json"
python3 "$SKILL_DIR/scripts/verify.py"   --work "$WORK"
python3 "$SKILL_DIR/scripts/assemble.py" --work "$WORK" \
        --case "$SKILL_DIR/examples/case.example.json" --out "$WORK/out"
cat "$WORK/out/result.json" | head -40
```

最后一次运行结果：`coverage=1.0`、`number_preservation=1.0`、`citation_preservation=1.0`、
`term_consistency=1.0`、`errors=0`、`case_status=complete`。
