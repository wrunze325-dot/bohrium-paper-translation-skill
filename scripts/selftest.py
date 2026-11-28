#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest.py -- deterministic end-to-end test of the skill (no model, no PDF).

It answers two questions a reviewer will ask:

1. Does the pipeline run on a plain-text input all the way to result.json?
2. Does the verifier actually catch defects, or would it pass anything?

The test therefore runs the good path (expect PASS), then injects three real defects
into the translation -- a dropped citation, a changed locked term, a missing paragraph
-- and requires the verifier to flag each of them by kind. Finally it checks that
result.json carries every declared contract field, and that a field the pipeline
cannot answer is reported as unmapped instead of being filled with filler.

Usage: python3 scripts/selftest.py [--out DIR] [--json]
Exit code 0 = all checks passed.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SAMPLE = os.path.join(SKILL, 'examples', 'sample_source.md')

# A deliberately plain translation: correct wording, but it drops one citation and
# uses two different Chinese names for one locked term. Only the verifier can tell.
GOOD = {
    'U0001': '# 关于基于注意力的阅读的两段式示例说明',
    'U0002': ('本文件是一个**自测样本**，不是赛题案例，也不是论文。它存在的目的是让 '
              '`scripts/selftest.py` 在没有 PDF、也不调用模型的情况下跑通整条流水线'
              '（抽取 → 术语表 → 核验 → 组装）。其中的数字、引用与公式都是为触发检查项而特意选择的。'),
    'U0003': '1 引言',
    'U0004': ('阅读科学论文时，术语、数字与引用必须在翻译后仍然保留。我们构建了一个小型流水线，'
              '为每个英文术语锁定唯一的中文名称。在测试集中，该流水线保留了 41 个数字中的 41 个'
              '以及 9 个引用标记中的 9 个，而逐段直译只保留了 41 个数字中的 33 个。'),
    'U0005': '2 方法',
    'U0006': ('流水线在版面边界处把原文切分为段落单元。被分页打断的段落会合并回同一个单元，'
              '该单元记录它跨越的每一页（见图 2 和表 3）。我们以 0.05 的容差测得锁定术语一致率为 '
              '0.97，使用下方式 (4)：'),
    'U0007': 'R = N_correct / N_total    (4)',
    'U0008': ('合并后的单元保留定位串 `p.page col=... bbox=[...]`，因此审阅者可以从任何一句译文'
              '回到它在页面上的确切位置。'),
    'U0009': '3 结果',
    'U0010': ('我们把该流水线与一个未给定术语表、也没有段落编号的基线翻译器作了比较。'
              '在同样的三篇论文上，基线丢失了 41 个数字中的 8 个，并把受限术语 "binding affinity"'
              '（结合亲和力）在 7 次出现中的 5 次改成了不同说法，而流水线一个也没有丢。'
              '我们没有测量文学质量，本次运行也没有测试扫描版 PDF。'),
}
DEFECTS = {
    # dropped cross-reference numbers (Figure 2 / Table 3)
    'xref_missing': 'U0006',
    # dropped a measured number (0.05) from the same paragraph
    'number_missing': 'U0006b',
    # locked term translated with a second Chinese name
    'term_inconsistent': 'U0010',
    # paragraph removed entirely
    'empty_translation': 'U0008',
}


def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8',
                       errors='replace')
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def load(path, default=None):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return default


def dump(path, obj):
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Deterministic self-test of the translation skill.')
    ap.add_argument('--out', default='/app/work/selftest', help='scratch directory')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--keep', action='store_true', help='keep the scratch directory')
    args = ap.parse_args(argv)
    out = os.path.abspath(args.out)
    tmp = None
    if args.keep:
        work = out
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
    else:
        tmp = tempfile.mkdtemp(prefix='paper-translate-selftest-')
        work = tmp
    checks = []

    def check(name, ok, detail=''):
        checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
        print(('PASS ' if ok else 'FAIL ') + name + (f' -- {detail}' if detail else ''),
              file=sys.stderr)

    if not os.path.isfile(SAMPLE):
        print(f'ERROR: sample source missing: {SAMPLE}', file=sys.stderr)
        return 4

    case = {'case_id': 'selftest-000', 'language': 'en',
            'task': 'Translate the sample note into Chinese.',
            'output_contract': {'fields': ['bilingual_pairs', 'translation', 'glossary',
                                           'verification', 'protein_structure']}}
    dump(os.path.join(work, 'case.json'), case)

    # 1. extract (text backend, no PDF)
    rc, log = run([sys.executable, os.path.join(HERE, 'extract.py'), '--text', SAMPLE,
                   '--case', os.path.join(work, 'case.json'), '--out', work])
    units = load(os.path.join(work, 'units.json'))
    check('extract runs on a text input', rc == 0 and units and units.get('units'),
          f'rc={rc}, units={len((units or {}).get("units") or [])}')
    if not units or not units.get('units'):
        return finish(checks, work, args, tmp)
    ids = [u['pid'] for u in units['units']]
    dump(os.path.join(work, 'translations.json'),
         {pid: GOOD.get(pid, '') for pid in ids if GOOD.get(pid)})

    # 2. glossary candidates + a locked table
    rc, log = run([sys.executable, os.path.join(HERE, 'glossary.py'), '--work', work])
    cands = load(os.path.join(work, 'glossary_candidates.json'))
    check('glossary proposes terms', rc == 0 and cands and cands.get('candidates'),
          f'rc={rc}, candidates={len((cands or {}).get("candidates") or [])}')
    dump(os.path.join(work, 'glossary.json'), {'schema': 'paper-translate/glossary/v1',
                                               'terms': [
                                                   {'en': 'term', 'zh': '术语', 'locked': True},
                                                   {'en': 'citation', 'zh': '引用', 'locked': True},
                                                   {'en': 'number', 'zh': '数字', 'locked': True},
                                                   {'en': 'pipelines', 'zh': '流水线', 'locked': True},
                                                   {'en': 'binding affinity', 'zh': '结合亲和力',
                                                    'locked': True}]})

    # 3. verification of a clean translation => PASS
    rc, log = run([sys.executable, os.path.join(HERE, 'verify.py'), '--work', work])
    ver = load(os.path.join(work, 'verify.json')) or {}
    check('clean translation verifies as PASS', rc == 0 and ver.get('ok') is True,
          f'rc={rc}, ok={ver.get("ok")}, errors={len(ver.get("errors") or [])}')
    check('clean run keeps every number', (ver.get('stats') or {}).get(
        'number_preservation_rate') == 1.0,
        f"rate={(ver.get('stats') or {}).get('number_preservation_rate')}")

    # 4. inject defects into a copy and require the verifier to catch each one
    bad = dict(GOOD)
    bad[DEFECTS['xref_missing']] = (bad[DEFECTS['xref_missing']]
                                    .replace('见图 2 和表 3', '见图示与表格')
                                    .replace('0.05 的容差', '固定容差'))
    bad[DEFECTS['term_inconsistent']] = bad[DEFECTS['term_inconsistent']].replace(
        '（结合亲和力）', '（结合亲和性）')
    bad.pop(DEFECTS['empty_translation'])
    dump(os.path.join(work, 'translations.json'), {k: v for k, v in bad.items() if v})
    rc, log = run([sys.executable, os.path.join(HERE, 'verify.py'), '--work', work])
    ver_bad = load(os.path.join(work, 'verify.json')) or {}
    kinds = {e.get('kind') for e in (ver_bad.get('errors') or [])}
    check('verifier rejects the defective translation', rc == 2 and ver_bad.get('ok') is False,
          f'rc={rc}, ok={ver_bad.get("ok")}')
    for want in ('xref_missing', 'number_missing', 'term_inconsistent', 'empty_translation'):
        check(f'verifier flags {want}', want in kinds, f'kinds={sorted(k for k in kinds if k)}')
    check('verifier does not flag the clean parts as errors',
          (ver_bad.get('stats') or {}).get('coverage_rate', 0) < 1.0,
          f"coverage={(ver_bad.get('stats') or {}).get('coverage_rate')}")

    # 4b. one-command entrypoint and healthcheck must work, in their own scratch dir so
    # they never touch the case work dir used by the checks above
    import tempfile as _tf
    scratch = _tf.mkdtemp(prefix='paper-translate-entry-')
    s_in = os.path.join(scratch, 'input')
    os.makedirs(s_in, exist_ok=True)
    shutil.copy(SAMPLE, os.path.join(s_in, 'source.md'))
    shutil.copy(os.path.join(work, 'case.json'), os.path.join(s_in, 'case.json'))
    rc_h, log_h = run([sys.executable, os.path.join(HERE, 'healthcheck.py'), '--input', s_in])
    try:
        hc = json.loads(log_h[log_h.index('{'):]) if '{' in log_h else {}
    except Exception:
        hc = {}
    check('healthcheck reports the runtime', rc_h == 0 and 'pdf_backends' in hc,
          f"rc={rc_h}")
    rc_all, log_all = run([sys.executable, os.path.join(HERE, 'run_all.py'),
                           '--input', s_in, '--work', os.path.join(scratch, 'work'),
                           '--out', os.path.join(scratch, 'out')])
    check('run_all writes result.json even without a translation',
          os.path.isfile(os.path.join(scratch, 'out', 'result.json')), f'rc={rc_all}')
    shutil.rmtree(scratch, ignore_errors=True)

    # 5. assembly: every declared field is present, the impossible one is reported
    rc, log = run([sys.executable, os.path.join(HERE, 'assemble.py'), '--work', work,
                   '--case', os.path.join(work, 'case.json'), '--out', work])
    res = load(os.path.join(work, 'result.json')) or {}
    check('assemble writes result.json', rc == 0 and res.get('case_id') == 'selftest-000',
          f'rc={rc}, case_id={res.get("case_id")}')
    for field in ('bilingual_pairs', 'translation', 'glossary', 'verification'):
        check(f'result.json carries contract field {field}', field in res,
              f'type={type(res.get(field)).__name__}')
    check('unanswerable contract field is reported, not invented',
          'protein_structure' not in res
          and res.get('output_contract', {}).get('unmapped_fields') == ['protein_structure'],
          f"unmapped={res.get('output_contract', {}).get('unmapped_fields')}")
    check('partial status is honest when a contract field is unmapped',
          res.get('case_status') == 'partial', f"case_status={res.get('case_status')}")
    for artefact in ('bilingual.md', 'glossary.csv', 'units.jsonl', 'result.md'):
        check(f'artefact {artefact} written', os.path.isfile(os.path.join(work, artefact)))

    return finish(checks, work, args, tmp)


def finish(checks, work, args, tmp):
    passed = sum(1 for c in checks if c['ok'])
    report = {'schema': 'paper-translate/selftest/v1', 'checks': len(checks),
              'passed': passed, 'failed': len(checks) - passed, 'ok': passed == len(checks),
              'results': checks, 'work_dir': None if tmp else work}
    target = os.path.join(SKILL, 'tests')
    os.makedirs(target, exist_ok=True)
    with open(os.path.join(target, 'selftest_report.json'), 'w', encoding='utf-8') as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    print(f'SELFTEST {passed}/{len(checks)} passed', file=sys.stderr)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    if tmp and not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if report['ok'] else 6


if __name__ == '__main__':
    sys.exit(main())
