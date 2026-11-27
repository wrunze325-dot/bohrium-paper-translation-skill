#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compare.py -- measure two translations of the SAME source with the SAME checks.

This is the anti-hand-waving tool for the "does the skill actually help" question.
Give it a baseline translation (what a plain paragraph-by-paragraph translator
produces) and a skill translation (what this skill produces), same units, same
locked term table, same verifier, and it prints the difference in measurable
quantities: coverage, number preservation, citation preservation, locked-term
consistency, and the number of hard errors.

Usage:
  python3 scripts/compare.py --work /app/work \\
      --baseline baseline_translations.json --skill translations.json \\
      --label-baseline "plain translation" --label-skill "this skill" \\
      [--out comparison.json]

The comparison is only as fair as the two inputs: same source units, same term
table, same verifier. It measures preservation and coverage, not style.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify as V  # noqa: E402


def load_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return default


def measure(units, translations, glossary_idx, target_lang):
    required = [u for u in units if u['required']]
    missing = [u['pid'] for u in required
               if not (translations.get(u['pid'], {}).get('text') or '').strip()]
    num_total = num_ok = cit_total = cit_ok = xref_total = xref_ok = 0
    errors = warnings = 0
    for u in units:
        tr = translations.get(u['pid']) or {'text': '', 'notes': []}
        if not u['translate']:
            continue
        issues = V.check_unit(u, tr, target_lang, glossary_idx)
        errors += sum(1 for i in issues if i['level'] == 'error')
        warnings += sum(1 for i in issues if i['level'] != 'error')
        if tr['text']:
            for n in u.get('numbers') or []:
                num_total += 1
                num_ok += 1 if V.ptok.contains_token(tr['text'], n['raw']) else 0
            for c in u.get('citations') or []:
                cit_total += 1
                cit_ok += 1 if V.ptok.contains_token(tr['text'], c) else 0
            import re
            for x in u.get('xrefs') or []:
                xref_total += 1
                xref_ok += 1 if all(V.ptok.contains_token(tr['text'], n)
                                    for n in re.findall(r'\d{1,3}[A-Za-z]?', x)) else 0
    term_hit = term_ok = 0
    for pid, hits in glossary_idx.items():
        tr = (translations.get(pid) or {}).get('text') or ''
        if not tr.strip():          # same rule as verify.py: untranslated != inconsistent
            continue
        for t in hits:
            term_hit += 1
            term_ok += 1 if t['zh'] in tr else 0

    def rate(a, b):
        return round(a / b, 4) if b else 1.0

    return {
        'required_units': len(required),
        'translated_required': len(required) - len(missing),
        'coverage_rate': rate(len(required) - len(missing), len(required)),
        'numbers_checked': num_total, 'numbers_preserved': num_ok,
        'number_preservation_rate': rate(num_ok, num_total),
        'citations_checked': cit_total, 'citations_preserved': cit_ok,
        'citation_preservation_rate': rate(cit_ok, cit_total),
        'xrefs_checked': xref_total, 'xrefs_preserved': xref_ok,
        'xref_preservation_rate': rate(xref_ok, xref_total),
        'term_occurrences': term_hit, 'term_matched': term_ok,
        'term_consistency_rate': rate(term_ok, term_hit),
        'errors': errors, 'warnings': warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description='Compare a baseline and a skill translation.')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--baseline', required=True)
    ap.add_argument('--skill', default=None, help='default: <work>/translations.json')
    ap.add_argument('--label-baseline', default='baseline')
    ap.add_argument('--label-skill', default='skill')
    ap.add_argument('--out', default=None)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)

    units_doc = load_json(os.path.join(args.work, 'units.json'))
    if not units_doc:
        print('ERROR: units.json missing', file=sys.stderr)
        return 4
    units = units_doc['units']
    target_lang = units_doc.get('target_language') or 'zh'
    terms, gfile = V.load_glossary(args.work)
    glossary_idx, _ = V.build_glossary_index(units, terms)
    base_tr, _ = V.load_translations(args.baseline)
    skill_tr, _ = V.load_translations(args.skill or os.path.join(args.work, 'translations.json'))
    a = measure(units, base_tr, glossary_idx, target_lang)
    b = measure(units, skill_tr, glossary_idx, target_lang)

    delta = {}
    for k in ('coverage_rate', 'number_preservation_rate', 'citation_preservation_rate',
              'xref_preservation_rate', 'term_consistency_rate'):
        delta[k] = round(b[k] - a[k], 4)
    delta['errors'] = b['errors'] - a['errors']
    report = {'schema': 'paper-translate/compare/v1', 'case_id': units_doc.get('case_id'),
              'glossary_terms': len(terms), 'baseline': {'label': args.label_baseline, **a},
              'skill': {'label': args.label_skill, **b}, 'delta_skill_minus_baseline': delta,
              'note': ('Both translations are scored by the same verifier against the same '
                       'source units and the same locked term table. The comparison measures '
                       'preservation and coverage, not literary quality.')}
    md = ['# Baseline vs skill comparison', '',
          f"- source: {units_doc.get('case_id')}  target: {target_lang}  "
          f"locked terms: {len(terms)}", '',
          f"| metric | {args.label_baseline} | {args.label_skill} | delta |", '|---|---|---|---|']
    rows = [('required units translated', 'translated_required', 'required_units'),
            ('coverage', 'coverage_rate', None),
            ('number preservation', 'number_preservation_rate', None),
            ('citation preservation', 'citation_preservation_rate', None),
            ('cross-ref preservation', 'xref_preservation_rate', None),
            ('locked-term consistency', 'term_consistency_rate', None),
            ('hard errors', 'errors', None)]
    for label, key, denom in rows:
        av, bv = a[key], b[key]
        if key.endswith('_rate'):
            md.append(f'| {label} | {av * 100:.1f}% | {bv * 100:.1f}% | '
                      f'{(bv - av) * 100:+.1f} pp |')
        elif denom:
            md.append(f'| {label} | {av}/{a[denom]} | {bv}/{a[denom]} | {bv - av:+d} |')
        else:
            md.append(f'| {label} | {av} | {bv} | {bv - av:+d} |')
    md += ['', report['note'], '']
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        with open(os.path.splitext(args.out)[0] + '.md', 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(md) + '\n')
    print('\n'.join(md), file=sys.stderr)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
