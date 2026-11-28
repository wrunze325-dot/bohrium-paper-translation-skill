#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""glossary.py -- build the term candidates that the translation must keep locked.

Term consistency is the failure mode a prompt alone cannot fix: the model sees
the word "encoder" on page 1 and "encoder" on page 9 as two independent choices.
So the skill extracts candidates BEFORE translation, the translator fills one
Chinese name per term, and verify.py checks every occurrence of the source term
in every translated paragraph against that one name.

Outputs (under --work):
  glossary_candidates.json  every candidate with counts, unit ids, sections, examples
  glossary_work.json        the table to fill: {"en", "zh", "locked", "count", "pids"}
                            pre-filled from the bundled seed glossary where possible
  glossary_todo.md          the same table as a readable to-do sheet
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ptok  # noqa: E402

SCHEMA = 'paper-translate/glossary-candidates/v1'
SEED_PATH = os.path.join(HERE, '..', 'resources', 'glossary_seed_zh.json')

STOP = set("""a an the and or but if then than that this these those of in on at to for from by
with without within into onto over under between among across per via as is are was were be been
being do does did done have has had having it its it's their there here we our you your they them
his her he she not no nor so such both each either neither all any some more most less least
very much many few several other another same own only just also then thus hence however
therefore while whereas because since although though unless until when where which who whom whose
what how why can could may might must shall should will would use used using shown show shows
shown present presents presented propose proposes proposed give gives given make makes made
take takes taken get gets got find finds found see see seen say says said new non pre post
fig figures table tables eq equation section sections ref refs et al e.g i.e etc vs
two three four five six seven eight nine ten one single multiple various different similar
first second third last based where whose does latter former respectively additionally
further furthermore moreover overall thus well able available possible necessary
""".split())
WEAK_HEAD = set(['the', 'a', 'an', 'this', 'these', 'that', 'its', 'their', 'our', 'we'])
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-_]{1,}")
GREEK = re.compile(r'[\u0391-\u03c9]')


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


def load_seed(path=None):
    seed = load_json(path or SEED_PATH, {}) or {}
    terms = seed.get('terms') if isinstance(seed, dict) else None
    out = {}
    for t in terms or []:
        en = (t.get('en') or '').strip()
        zh = (t.get('zh') or '').strip()
        if en and zh:
            out[en.lower()] = {'en': en, 'zh': zh, 'domain': t.get('domain') or 'general'}
    return out


def content_words(text):
    return [w for w in LATIN_WORD.findall(text or '') if w.lower() not in STOP]


def collect_candidates(units, min_count=2, max_terms=80):
    counts = Counter()
    pids = defaultdict(set)
    sections = defaultdict(set)
    first_example = {}
    pron = defaultdict(Counter)          # term -> surface variants
    title_units, abstract_units = set(), set()

    for u in units:
        kind = u.get('kind')
        if kind in ('meta', 'header', 'footer'):
            continue
        if kind == 'title':
            title_units.add(u['pid'])
        if kind == 'abstract':
            abstract_units.add(u['pid'])
        text = u.get('text') or ''
        toks = LATIN_WORD.findall(text)
        low = [t.lower() for t in toks]
        # 1-4 grams of content words, keeping surface form
        for n in (1, 2, 3, 4):
            for i in range(len(toks) - n + 1):
                gram = toks[i:i + n]
                if any(g.lower() in WEAK_HEAD for g in gram[:1]):
                    continue
                if any(g.lower() in STOP and not (g.isupper() or len(g) <= 2) for g in gram):
                    # an acronym inside a phrase is fine, a stopword is not
                    if any(g.lower() in STOP for g in gram):
                        continue
                if not gram or gram[0].lower() in STOP:
                    continue
                phrase = ' '.join(gram)
                if len(phrase) < 3:
                    continue
                # reject phrases that are made only of numbers/punctuation
                if not re.search(r'[A-Za-z]{2}', phrase):
                    continue
                key = phrase.lower()
                counts[key] += 1
                pron[key][phrase] += 1
                pids[key].add(u['pid'])
                if u.get('section'):
                    sections[key].add(u['section'])
                first_example.setdefault(key, (u['pid'], text[:240]))
        # definitions: "long short-term memory (LSTM)" -> keep the acronym too
        for m in re.finditer(r'([A-Z][A-Za-z\- ]{2,50}?)\s*\(([A-Z][A-Z0-9]{1,8})\)', text):
            acr = m.group(2)
            key = acr.lower()
            counts[key] += 1
            pron[key][acr] += 1
            pids[key].add(u['pid'])

    # merge simple plural / singular variants onto one candidate
    for key in [k for k in list(counts) if k.endswith('s') and len(k) > 3]:
        if key not in counts:
            continue
        for sing in (key[:-1], key[:-2] if key.endswith('es') else key[:-1],
                     key[:-3] + 'y' if key.endswith('ies') else key[:-1]):
            if sing in counts and sing != key:
                counts[sing] += counts.pop(key)
                pron[sing].update(pron.pop(key, Counter()))
                pids[sing] |= pids.pop(key, set())
                sections[sing] |= sections.pop(key, set())
                break

    # protected identifiers (acronyms / chemical / gene names) are terms too
    for u in units:
        for t in u.get('protected') or []:
            if t['type'] in ('acronym', 'chem') and len(t['text']) >= 2:
                key = t['text'].lower()
                counts[key] += 1
                pron[key][t['text']] += 1
                pids[key].add(u['pid'])

    scored = []
    for key, c in counts.items():
        if c < min_count and not (pids[key] & (title_units | abstract_units)):
            continue
        variants = [w for w, _ in pron[key].most_common()]
        surface = next((w for w in variants if w.lower() == key), variants[0])
        words = surface.split()
        if len(words) > 4:
            continue
        # a candidate must carry meaning: not a bare function word, not a date
        if key in STOP or re.fullmatch(r'[\d\W]+', surface):
            continue
        boost = 0.0
        if pids[key] & title_units:
            boost += 1.5
        if pids[key] & abstract_units:
            boost += 0.8
        if surface.isupper() and len(surface) <= 8:
            boost += 0.8                       # acronym
        if any(ch.isdigit() for ch in surface):
            boost -= 0.4
        score = c * (1 + 0.35 * (len(words) - 1)) + boost
        scored.append({
            'en': surface, 'variants': [w for w, _ in pron[key].most_common(4)],
            'count': c, 'score': round(score, 2), 'pids': sorted(pids[key]),
            'sections': sorted(x for x in sections[key] if x)[:4],
            'example': first_example.get(key, ('', ''))[1],
        })
    scored.sort(key=lambda x: (-x['score'], x['en'].lower()))
    # de-duplicate: keep the longest phrase when a shorter one is a substring
    kept, seen_norm = [], set()
    for cand in scored:
        norm = re.sub(r'\s+', ' ', cand['en'].lower())
        if norm in seen_norm:
            continue
        if any(norm != other and norm in other.split() for other in seen_norm if len(other.split()) > 1):
            continue
        seen_norm.add(norm)
        kept.append(cand)
        if len(kept) >= max_terms:
            break
    return kept


def main(argv=None):
    ap = argparse.ArgumentParser(description='Term candidates + locked glossary work table.')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--seed', default=None, help='alternate seed glossary json')
    ap.add_argument('--min-count', type=int, default=2)
    ap.add_argument('--max-terms', type=int, default=80)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)

    units_doc = load_json(os.path.join(args.work, 'units.json'))
    if not units_doc:
        print('ERROR: units.json not found; run extract.py first', file=sys.stderr)
        return 4
    units = units_doc['units']
    seed = load_seed(args.seed)
    provided = load_json(os.path.join(args.work, 'glossary_provided.json')) or {}
    provided_terms = {t['en'].lower(): t for t in (provided.get('terms') or [])
                      if t.get('en') and t.get('zh')}
    for k, v in provided_terms.items():          # the case's own table wins
        seed[k] = {'en': v['en'], 'zh': v['zh'], 'domain': 'provided'}
    cands = collect_candidates(units, args.min_count, args.max_terms)

    # the work table: seed hits are pre-translated, everything else waits for the translator
    work, prefilled = [], 0
    for c in cands:
        hit = seed.get(c['en'].lower()) or seed.get(re.sub(r's$', '', c['en'].lower()))
        zh = hit['zh'] if hit else ''
        if zh:
            prefilled += 1
        from_case = c['en'].lower() in provided_terms
        work.append({'en': c['en'], 'zh': zh, 'locked': bool(zh), 'count': c['count'],
                     'pids': c['pids'][:80],
                     'domain': 'provided' if from_case else (hit['domain'] if hit else ''),
                     'source': 'provided' if from_case else ('seed' if hit else 'extracted'),
                     'note': '来自 case 提供的术语表（评测口径）' if from_case else ''})

    # the case's own glossary is a contract: keep every row even when the term never
    # shows up as a candidate, and put those rows first so they are never dropped
    have = {w['en'].lower() for w in work}
    provided_rows = [{'en': v['en'], 'zh': v['zh'], 'locked': True, 'count': '',
                      'pids': [], 'domain': 'provided', 'source': 'provided', 'note': ''}
                     for k, v in provided_terms.items() if k not in have]
    if provided_rows:
        work = provided_rows + work
        prefilled += len(provided_rows)

    doc = {'schema': SCHEMA, 'case_id': units_doc.get('case_id'),
           'provided_terms': len(provided_terms),
           'source_language': units_doc.get('source_language'),
           'target_language': units_doc.get('target_language'),
           'seed_terms_loaded': len(seed), 'candidates': cands,
           'how_to_use': ('Fill zh for the terms that matter in this paper, set locked=true, '
                          'then save as glossary.json next to units.json. verify.py enforces '
                          'every locked term in every paragraph.')}
    write_json(os.path.join(args.work, 'glossary_candidates.json'), doc)
    write_json(os.path.join(args.work, 'glossary_work.json'),
               {'schema': 'paper-translate/glossary-work/v1',
                'case_id': units_doc.get('case_id'),
                'target_language': units_doc.get('target_language'),
                'terms': work})

    lines = ['# Glossary to fill', '',
             f"- case: {units_doc.get('case_id')}  source: {units_doc.get('source_language')}"
             f"  target: {units_doc.get('target_language')}",
             f"- candidates: {len(cands)}; pre-filled from seed: {prefilled}",
             '', 'Fill `zh` for every term that must stay identical across the whole paper,',
             'set `locked: true`, and save the file as `glossary.json`. Pre-filled rows come',
             'from the bundled seed glossary: keep them unless the paper uses a different',
             'established name (then change zh AND the same name must be used everywhere).',
             '', '| # | en | zh (fill) | locked | count | seen in |', '|---|---|---|---|---|---|']
    for i, w in enumerate(work, 1):
        where = ', '.join(w['pids'][:4])
        lines.append(f"| {i} | {w['en']} | {w['zh']} | {'yes' if w['locked'] else ''} | "
                     f"{w['count']} | {where} |")
    with open(os.path.join(args.work, 'glossary_todo.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')

    summary = {'status': 'ok', 'candidates': len(cands), 'prefilled': prefilled,
               'seed_terms': len(seed), 'work': os.path.join(args.work, 'glossary_work.json')}
    print('GLOSSARY ' + json.dumps(summary, ensure_ascii=False), file=sys.stderr)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
