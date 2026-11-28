#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify.py -- mechanically check a translation against its source units.

The claim this skill makes is not "the translation reads well"; it is "the
translation can be audited". Every check below compares a translated paragraph
with the source paragraph it claims to correspond to:

  coverage            every required unit has a non-empty translation, no extra ids
  numbers / units     every number, unit, percentage and range survives
  citations           [12] and (Author et al., 2017) survive verbatim
  cross-references    Fig. 2 / Table 3 / Eq. (4) keep their number
  formulas            display formulas are reproduced, not translated away
  glossary            one locked Chinese name per source term, in every paragraph
  hallucinated data   long numbers in the target that the source does not contain
  negation            "not/no/only/except" must leave a negation in the target
  completeness        paragraph length ratio far below expectation = dropped content

Errors must be repaired. Warnings and human_review items are reported as-is: the
skill never silently turns an uncertain item into a confident one.

Inputs  : units.json, translations.json, glossary.json (or glossary_work.json)
Outputs : verify.json, verify_report.md
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ptok  # noqa: E402

SCHEMA = 'paper-translate/verify/v1'
CJK = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z\-']{1,}")
NEG_SRC = re.compile(r'\b(not|no|never|none|neither|nor|cannot|can not|without|except|only|'
                     r'fail(?:s|ed)?|absence|lack(?:s|ing)?|unable|unless)\b', re.I)
NEG_TGT = re.compile(r'[不无未非没否仅只除缺禁免]|并非|没有|无法|不得|不能|以外的?')
XREF_LABEL_TGT = re.compile(r'(图|表|式|方程|章节|附录|算法|补充材料|Fig|Table|Eq|Section)', re.I)


def _run_meta_path(work):
    return os.path.join(work, 'run_meta.json')


def _run_meta_update(work, stage, started=None, seconds=None, extra=None):
    """Record stage timing so result.json can report effort honestly."""
    import datetime
    path = _run_meta_path(work)
    try:
        with open(path, encoding='utf-8') as fh:
            meta = json.load(fh)
    except Exception:
        meta = {}
    entry = {'started_at': started, 'seconds': round(seconds, 2) if seconds is not None else None}
    if extra:
        entry.update(extra)
    meta[stage] = entry
    try:
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _excerpt(text, token, width=28):
    """A short window around the token, so a reviewer sees it in context."""
    if not text:
        return ''
    i = text.find(token)
    if i < 0:
        return ''
    a, b = max(0, i - width), min(len(text), i + len(token) + width)
    return ('…' if a else '') + text[a:b].replace('\n', ' ') + ('…' if b < len(text) else '')


def load_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------------- inputs
def load_translations(path):
    """Accept mapping, list, or {"translations": ...}; return {pid: {text, notes}}."""
    raw = load_json(path)
    if raw is None:
        return {}, ['translations file missing or not valid JSON']
    notes = []
    if isinstance(raw, dict) and 'translations' in raw:
        raw = raw['translations']
    out = {}
    if isinstance(raw, dict):
        for pid, val in raw.items():
            if isinstance(val, str):
                out[pid] = {'text': val, 'notes': []}
            elif isinstance(val, dict):
                out[pid] = {'text': val.get('zh') or val.get('translation') or val.get('text') or '',
                            'notes': val.get('notes') or []}
            else:
                notes.append(f'{pid}: unsupported value type {type(val).__name__}')
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            pid = item.get('pid') or item.get('id')
            if not pid:
                continue
            out[pid] = {'text': item.get('zh') or item.get('translation') or item.get('text') or '',
                        'notes': item.get('notes') or []}
    else:
        notes.append(f'translations must be a mapping or a list, got {type(raw).__name__}')
    return out, notes


def load_glossary(work):
    for name in ('glossary.json', 'glossary_work.json', 'glossary_candidates.json'):
        doc = load_json(os.path.join(work, name))
        if not doc:
            continue
        rows = doc.get('terms') if isinstance(doc, dict) else doc
        if not isinstance(rows, list):
            continue
        terms = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            en = (r.get('en') or '').strip()
            zh = (r.get('zh') or '').strip()
            if not en or not zh:
                continue
            if r.get('locked') is False:
                continue
            terms.append({'en': en, 'zh': zh, 'locked': True, 'source': name})
        if terms:
            return terms, name
    return [], None


# --------------------------------------------------------------------------- checks
def _strip_protected(text, spans):
    if not spans:
        return text
    chars = list(text)
    for s in spans:
        for i in range(s['start'], min(s['end'], len(chars))):
            chars[i] = ' '
    return ''.join(chars)


def check_unit(u, tr, target_lang, glossary_idx):
    text, target = u.get('text') or '', tr['text'] or ''
    issues = []
    if not target.strip():
        if u['required']:
            issues.append({'level': 'error', 'kind': 'empty_translation',
                           'detail': 'required unit has no translation'})
        else:
            issues.append({'level': 'warning', 'kind': 'optional_untranslated',
                           'detail': f"optional {u['kind']} unit left untranslated - state the "
                                     f"reason in result.json uncertainties"})
        return issues

    # ---- numbers -------------------------------------------------------------
    for n in u.get('numbers') or []:
        raw = n['raw']
        if ptok.contains_token(target, raw):
            continue
        core = re.sub(r'[^\d.]', '', raw)
        big = len(core.replace('.', '')) >= 3 or '.' in core or '%' in raw or any(
            ch in raw for ch in '\u2030\u00b0')
        issues.append({'level': 'error' if big else 'warning',
                       'kind': 'number_missing' if big else 'number_missing_minor',
                       'detail': f'number {raw!r} not found in the translation',
                       'source': text[:200]})

    # ---- citations -----------------------------------------------------------
    for c in u.get('citations') or []:
        if not ptok.contains_token(target, c):
            issues.append({'level': 'error', 'kind': 'citation_missing',
                           'detail': f'citation {c!r} not found in the translation'})

    # ---- cross references ----------------------------------------------------
    for x in u.get('xrefs') or []:
        nums = re.findall(r'\d{1,3}[A-Za-z]?', x)
        missing = [n for n in nums if not ptok.contains_token(target, n)]
        if missing:
            issues.append({'level': 'error', 'kind': 'xref_missing',
                           'detail': f'{x!r}: number(s) {missing} missing in the translation'})
        elif not XREF_LABEL_TGT.search(target):
            issues.append({'level': 'warning', 'kind': 'xref_label_missing',
                           'detail': f'{x!r}: the reference number is kept but no 图/表/式 label appears'})

    # ---- formulas ------------------------------------------------------------
    if u.get('kind') == 'formula':
        src = u.get('rich_text') or text
        if ptok.normalize(src) not in ptok.normalize(target) and src not in target:
            issues.append({'level': 'error', 'kind': 'formula_changed',
                           'detail': 'display formula must be reproduced verbatim (number kept)'})
    else:
        for f in u.get('formulas') or []:
            if ptok.normalize(f) not in ptok.normalize(target):
                issues.append({'level': 'warning', 'kind': 'inline_formula_changed',
                               'detail': f'inline formula {f!r} not reproduced'})

    # ---- glossary ------------------------------------------------------------
    for term in glossary_idx.get(u['pid'], []):
        if term['zh'] and term['zh'] not in target:
            issues.append({'level': 'error', 'kind': 'term_inconsistent',
                           'detail': f"term {term['en']!r} must be {term['zh']!r} here",
                           'pid': u['pid']})

    # ---- hallucinated long numbers ------------------------------------------
    src_norm = {n['norm'] for n in (u.get('numbers') or [])}
    tgt_spans = ptok.extract(target)
    for t in tgt_spans:
        if t['type'] != 'number':
            continue
        norm = ptok.normalize(t['text'])
        digits = re.sub(r'[^\d]', '', norm)
        if len(digits) >= 3 and norm not in src_norm and not any(
                norm in s or s in norm for s in src_norm):
            issues.append({'level': 'warning', 'kind': 'number_not_in_source',
                           'detail': f'number {t["text"]!r} appears in the translation only'})

    # ---- negation ------------------------------------------------------------
    if NEG_SRC.search(text) and not NEG_TGT.search(target):
        issues.append({'level': 'warning', 'kind': 'negation_unverified',
                       'detail': 'source has a negation/limit word; the translation has no '
                                 'negation marker - human review required'})

    # ---- untranslated / length ----------------------------------------------
    # how much of this unit is protected token surface? a formula-only paragraph is
    # legitimately untranslated prose; only require target-language text for prose
    prot_chars = sum(t['end'] - t['start'] for t in ptok.extract(text))
    prose_chars = max(0, len(text) - prot_chars)
    if target_lang == 'zh':
        if not CJK.search(target) and prose_chars >= 25 and (u.get('word_count') or 0) >= 8:
            issues.append({'level': 'error', 'kind': 'not_chinese',
                           'detail': 'target language is zh but the translation has no CJK text'})
        elif CJK.search(target):
            visible = _strip_protected(target, tgt_spans)
            runs = re.findall(r"(?:[A-Za-z][A-Za-z\-']+\s+){3,}[A-Za-z][A-Za-z\-']+", visible)
            if runs:
                issues.append({'level': 'warning', 'kind': 'untranslated_run',
                               'detail': 'long Latin run left untranslated: ' + runs[0][:80]})
    words = max(1, u.get('word_count') or len(text.split()))
    ratio = len(target) / words
    if target_lang == 'zh' and ratio < 0.6:
        issues.append({'level': 'error', 'kind': 'too_short',
                       'detail': f'translation is {ratio:.2f} chars per source word '
                                 f'(expected >= 0.6): content likely dropped'})
    elif target_lang == 'zh' and ratio > 4.0:
        issues.append({'level': 'warning', 'kind': 'too_long',
                       'detail': f'translation is {ratio:.2f} chars per source word (expected <= 4)'})
    return issues


def build_glossary_index(units, terms):
    """term occurrence per unit, matching case-insensitively on word boundaries."""
    idx, stats = {}, {'occurrences': 0, 'units_with_terms': 0}
    if not terms:
        return idx, stats
    patterns = []
    for t in terms:
        en = t['en']
        rx = re.compile(r'(?<![\w-])' + re.escape(en).replace(r'\ ', r'\s+') + r'(?![\w-])', re.I)
        patterns.append((t, rx))
    for u in units:
        if not u.get('translate'):
            continue
        hits = []
        for t, rx in patterns:
            if rx.search(u.get('text') or ''):
                hits.append(t)
                stats['occurrences'] += 1
        if hits:
            idx[u['pid']] = hits
            stats['units_with_terms'] += 1
    return idx, stats


# --------------------------------------------------------------------------- main
def run(args):
    import datetime
    t_start = datetime.datetime.now()
    work = args.work
    units_doc = load_json(os.path.join(work, 'units.json'))
    if not units_doc:
        print('ERROR: units.json not found; run extract.py first', file=sys.stderr)
        return 4
    units = units_doc['units']
    target_lang = args.target_lang or units_doc.get('target_language') or 'zh'
    translations, load_notes = load_translations(os.path.join(work, 'translations.json'))
    terms, glossary_file = load_glossary(work)
    glossary_idx, term_stats = build_glossary_index(units, terms)

    by_pid = {u['pid']: u for u in units}
    errors, warnings = [], []
    per_unit = {}
    required = [u for u in units if u['required']]
    translatable = [u for u in units if u['translate']]

    unknown = [pid for pid in translations if pid not in by_pid]
    for pid in unknown:
        errors.append({'level': 'error', 'kind': 'unknown_pid',
                       'detail': f'translation for {pid!r} does not match any unit id'})
    missing = [u['pid'] for u in required if not (translations.get(u['pid'], {}).get('text') or '').strip()]

    num_total = num_ok = cit_total = cit_ok = xref_total = xref_ok = 0
    items = []          # item-level audit rows: one row per preserved/checked token
    for u in units:
        tr = translations.get(u['pid']) or {'text': '', 'notes': []}
        if not u['translate']:
            if u['kind'] == 'formula':
                tr = {'text': u.get('rich_text') or u['text'], 'notes': []}
            elif not tr['text']:
                per_unit[u['pid']] = {'status': 'verbatim', 'issues': []}
                continue
        issues = check_unit(u, tr, target_lang, glossary_idx)
        errs = [i for i in issues if i['level'] == 'error']
        warns = [i for i in issues if i['level'] != 'error']
        errors.extend(dict(i, pid=u['pid']) for i in errs)
        warnings.extend(dict(i, pid=u['pid']) for i in warns)
        per_unit[u['pid']] = {'status': 'fail' if errs else ('warn' if warns else 'ok'),
                              'issues': issues,
                              'patched': False}
        if tr['text']:
            for n in u.get('numbers') or []:
                num_total += 1
                ok = ptok.contains_token(tr['text'], n['raw'])
                num_ok += 1 if ok else 0
                items.append({'pid': u['pid'], 'type': 'number', 'source': n['raw'],
                              'status': 'pass' if ok else 'fail',
                              'target_excerpt': _excerpt(tr['text'], n['raw'])})
            for c in u.get('citations') or []:
                cit_total += 1
                ok = ptok.contains_token(tr['text'], c)
                cit_ok += 1 if ok else 0
                items.append({'pid': u['pid'], 'type': 'citation', 'source': c,
                              'status': 'pass' if ok else 'fail',
                              'target_excerpt': _excerpt(tr['text'], c)})
            for x in u.get('xrefs') or []:
                xref_total += 1
                ok = all(ptok.contains_token(tr['text'], n)
                         for n in re.findall(r'\d{1,3}[A-Za-z]?', x))
                xref_ok += 1 if ok else 0
                items.append({'pid': u['pid'], 'type': 'xref', 'source': x,
                              'status': 'pass' if ok else 'fail',
                              'target_excerpt': _excerpt(tr['text'], x)})

    # glossary consistency: a locked term counts as consistent when its zh appears
    # in every unit that contains the source term
    term_bad = term_hit_units = term_matched_units = 0
    for pid, hits in glossary_idx.items():
        tr = (translations.get(pid) or {}).get('text') or ''
        if not tr.strip():          # untranslated units are a coverage problem, not a term one
            continue
        for t in hits:
            term_hit_units += 1
            if t['zh'] in tr:
                term_matched_units += 1
            else:
                term_bad += 1

    for pid, hits in glossary_idx.items():
        tr = (translations.get(pid) or {}).get('text') or ''
        if not tr.strip():
            continue
        for t in hits:
            ok = t['zh'] in tr
            items.append({'pid': pid, 'type': 'term', 'source': t['en'],
                          'target': t['zh'], 'status': 'pass' if ok else 'fail',
                          'target_excerpt': _excerpt(tr, t['zh'])})

    def rate(a, b):
        return round(a / b, 4) if b else 1.0

    stats = {
        'units': len(units),
        'translatable': len(translatable),
        'required': len(required),
        'required_translated': len(required) - len(missing),
        'coverage_rate': rate(len(required) - len(missing), len(required)),
        'numbers_checked': num_total, 'numbers_preserved': num_ok,
        'number_preservation_rate': rate(num_ok, num_total),
        'citations_checked': cit_total, 'citations_preserved': cit_ok,
        'citation_preservation_rate': rate(cit_ok, cit_total),
        'xrefs_checked': xref_total, 'xrefs_preserved': xref_ok,
        'xref_preservation_rate': rate(xref_ok, xref_total),
        'terms_locked': len(terms),
        'term_occurrences_in_units': term_hit_units,
        'term_matched_units': term_matched_units,
        'term_consistency_rate': rate(term_matched_units, term_hit_units),
        'cross_page_units': sum(1 for u in units if len(u.get('pages') or []) > 1),
        'verification_items': len(items),
        'verification_items_passed': sum(1 for i in items if i['status'] == 'pass'),
        'errors': len(errors), 'warnings': len(warnings),
        'missing_pids': missing,
    }
    ok = (not missing) and stats['coverage_rate'] >= args.min_coverage and not errors
    human_review = []
    for w in warnings:
        if w['kind'] in ('negation_unverified', 'untranslated_run', 'number_not_in_source',
                         'xref_label_missing'):
            human_review.append({'pid': w.get('pid'), 'kind': w['kind'], 'detail': w['detail']})
    human_review.extend({'pid': u['pid'], 'kind': 'fragment_unit',
                         'detail': 'paragraph begins mid-sentence in the source; check the '
                                   'previous paragraph was not duplicated'} for u in units
                        if 'fragment' in (u.get('flags') or []))

    doc = {
        'schema': SCHEMA,
        'case_id': units_doc.get('case_id'),
        'generated_at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
        'target_language': target_lang,
        'glossary_file': glossary_file,
        'thresholds': {'min_coverage': args.min_coverage},
        'ok': ok,
        'stats': stats,
        'errors': errors,
        'warnings': warnings,
        'human_review': human_review,
        'load_notes': load_notes,
        'per_unit': per_unit,
        'items': items[:8000],
    }
    write_json(os.path.join(work, 'verify.json'), doc)
    _run_meta_update(work, 'verify',
                     started=t_start.isoformat(timespec='seconds'),
                     seconds=(datetime.datetime.now() - t_start).total_seconds(),
                     extra={'errors': len(errors), 'warnings': len(warnings),
                            'items': len(items)})

    # readable report
    lines = ['# Translation verification report', '',
             f"- case: {units_doc.get('case_id')}  target: {target_lang}  glossary: {glossary_file}",
             f"- verifier verdict: **{'PASS (mechanically)' if ok else 'NEEDS REPAIR'}**", '',
             '| metric | value |', '|---|---|',
             f"| required units translated | {stats['required_translated']}/{stats['required']} "
             f"({stats['coverage_rate'] * 100:.1f}%) |",
             f"| numbers preserved | {num_ok}/{num_total} ({stats['number_preservation_rate'] * 100:.1f}%) |",
             f"| citations preserved | {cit_ok}/{cit_total} ({stats['citation_preservation_rate'] * 100:.1f}%) |",
             f"| cross-refs preserved | {xref_ok}/{xref_total} ({stats['xref_preservation_rate'] * 100:.1f}%) |",
             f"| locked-term consistency | {term_matched_units}/{term_hit_units} "
             f"({stats['term_consistency_rate'] * 100:.1f}%) |",
             f"| cross-page merged paragraphs | {stats['cross_page_units']} |",
             f"| errors / warnings | {len(errors)} / {len(warnings)} |", '']
    if missing:
        lines.append('## Missing translations (must fix)')
        lines.extend(f'- `{p}`' for p in missing)
        lines.append('')
    if errors:
        lines.append('## Errors (must fix)')
        for e in errors[:120]:
            lines.append(f"- `{e.get('pid')}` **{e['kind']}** — {e['detail']}")
        lines.append('')
    if warnings:
        lines.append('## Warnings (review, do not silently ignore)')
        for w in warnings[:120]:
            lines.append(f"- `{w.get('pid')}` **{w['kind']}** — {w['detail']}")
        lines.append('')
    if human_review:
        lines.append('## Items that need a human decision')
        for h in human_review[:80]:
            lines.append(f"- `{h['pid']}` **{h['kind']}** — {h['detail']}")
        lines.append('')
    with open(os.path.join(work, 'verify_report.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')

    summary = {'status': 'ok' if ok else 'needs_repair', 'ok': ok,
               'coverage': stats['coverage_rate'],
               'number_preservation': stats['number_preservation_rate'],
               'citation_preservation': stats['citation_preservation_rate'],
               'term_consistency': stats['term_consistency_rate'],
               'verification_items': len(items),
        'verification_items_passed': sum(1 for i in items if i['status'] == 'pass'),
        'errors': len(errors), 'warnings': len(warnings),
               'missing': len(missing), 'report': os.path.join(work, 'verify_report.md')}
    print('VERIFY ' + json.dumps(summary, ensure_ascii=False), file=sys.stderr)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    return 0 if ok else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description='Verify a translation against the source units.')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--target-lang', default=None)
    ap.add_argument('--min-coverage', type=float, default=1.0)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    return run(args)


if __name__ == '__main__':
    sys.exit(main())
