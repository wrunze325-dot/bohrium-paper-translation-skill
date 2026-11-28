#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract.py -- turn a scientific paper into paragraph-level translation units.

Input   : a PDF (layout-aware reading order, cross-page/column paragraph merge)
          or a plain-text / Markdown copy when no text layer exists.
Output  : units.json   stable paragraph ids + page/bbox locators + protected tokens
          units.md     the same list as a readable working sheet for the translator
          material_index.json  what was read, what failed, what is uncertain

Design rules
------------
* A unit id is stable and never invented: it is assigned from document order and
  kept in every downstream file (translations, verification, result.json), so a
  reviewer can walk translation -> source paragraph in one step.
* A paragraph split by a page or column break is merged back into ONE unit and
  records every page it spans. A lost or duplicated paragraph is the most common
  long-document translation failure, so the merge is recorded, not silent.
* Numbers / units / citations / cross-references / formulas are extracted as
  protected tokens here and re-checked in verify.py with the same rules.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import traceback
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ptok  # noqa: E402

SCHEMA = 'paper-translate/units/v1'

TEXT_EXT = ('.txt', '.md', '.markdown', '.text', '.tex')
PDF_EXT = ('.pdf',)

KIND_BY_TYPE = {
    'title': 'title', 'authors': 'meta', 'abstract': 'abstract', 'heading': 'heading',
    'caption': 'caption', 'table': 'table', 'formula': 'formula', 'figure_label': 'figure_label',
    'footnote': 'footnote', 'header': 'header', 'footer': 'footer', 'reference': 'reference',
    'body': 'body',
}
REQUIRED_KINDS = {'title', 'abstract', 'heading', 'body', 'caption'}
OPTIONAL_KINDS = {'table', 'formula', 'footnote', 'reference'}
SKIP_KINDS = {'header', 'footer', 'figure_label', 'meta'}
PRIORITY = {'title': 1, 'abstract': 1, 'heading': 1, 'body': 2, 'caption': 3,
            'table': 3, 'formula': 2, 'footnote': 4, 'reference': 4, 'meta': 9}

HEADING_SKIP = re.compile(r'^\s*(?:\d+(?:\.\d+)*)?\.?\s*(References|Bibliography|Acknowledg|'
                          r'Appendix|Supplementary|Author Contributions|Funding|Conflicts? of Interest)',
                          re.I)
REF_HEADING = re.compile(r'^\s*(?:\d+(?:\.\d+)*)?\.?\s*(References|Bibliography|参考文献)\b', re.I)
ABSTRACT_HEADING = re.compile(r'^\s*(?:\d+\.?\s*)?(Abstract|摘要)\b', re.I)
CJK_RE = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')


# --------------------------------------------------------------------------- io utils
def log(msg):
    print(msg, file=sys.stderr)


def read_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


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


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# --------------------------------------------------------------------------- case
def load_case(input_dir, case_path=None):
    """Read /input/case.json without assuming a schema; keep unknown keys."""
    cand = case_path or os.path.join(input_dir, 'case.json')
    case = read_json(cand, None)
    if case is None:
        return {'case_id': None, 'path': None, 'raw': {}, 'output_contract': {}}
    return {'case_id': case.get('case_id') or case.get('id'),
            'path': cand, 'raw': case,
            'output_contract': case.get('output_contract') or {}}



def _norm_glossary_rows(rows):
    """Normalise many glossary shapes to [{en, zh}]."""
    out = []
    if isinstance(rows, dict):
        rows = [{'en': k, 'zh': v} for k, v in rows.items()]
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        en = r.get('en') or r.get('term') or r.get('source') or r.get('english') or r.get('src')
        zh = r.get('zh') or r.get('translation') or r.get('target') or r.get('chinese') or r.get('dst')
        if isinstance(en, str) and isinstance(zh, str) and en.strip() and zh.strip():
            out.append({'en': en.strip(), 'zh': zh.strip(),
                        'note': r.get('note') or r.get('notes') or ''})
    return out


def load_provided_glossary(input_dir, case_raw):
    """A case may ship its own glossary (same table for baseline and skill runs).
    Use it when present: it is the evaluation's terminology contract."""
    found, notes = [], []
    raw_case = case_raw or {}
    for key in ('glossary', 'terms', 'terminology', 'term_table', 'glossary_path',
                'terminology_path'):
        val = raw_case.get(key)
        if not val:
            continue
        if isinstance(val, str):
            path = val if os.path.isabs(val) else os.path.join(input_dir, val)
            if os.path.isfile(path):
                found += _glossary_from_file(path)
            else:
                notes.append(f'case.{key} -> {val} not found')
        elif isinstance(val, (list, dict)):
            found += _norm_glossary_rows(val)
    if os.path.isdir(input_dir):
        for name in sorted(os.listdir(input_dir)):
            low = name.lower()
            if 'glossary' in low or 'term' in low:
                path = os.path.join(input_dir, name)
                if os.path.isfile(path):
                    found += _glossary_from_file(path)
    seen, dedup = set(), []
    for row in found:
        k = row['en'].lower()
        if k in seen:
            continue
        seen.add(k)
        dedup.append(row)
    return {'schema': 'paper-translate/glossary/v1', 'source': 'provided_by_case',
            'terms': [dict(t, locked=True) for t in dedup]}, notes


def _glossary_from_file(path):
    low = path.lower()
    rows = []
    try:
        if low.endswith('.json'):
            doc = read_json(path) or {}
            rows = _norm_glossary_rows(doc.get('terms') if isinstance(doc, dict) else doc)
        else:
            with open(path, encoding='utf-8', errors='replace') as fh:
                lines = [ln.rstrip('\n') for ln in fh]
            for i, line in enumerate(lines):
                if not line.strip():
                    continue
                if i == 0 and any(h in line.lower() for h in ('en,', 'en\t', 'term,', 'source,')):
                    continue          # header row
                parts = None
                for sep in ('\t', ',', '|', '=', '->', ':'):
                    if sep in line:
                        parts = [x.strip() for x in line.split(sep, 1)]
                        break
                if parts and len(parts) == 2 and parts[0] and parts[1]:
                    rows.append({'en': parts[0], 'zh': parts[1]})
    except Exception:
        return []
    return rows


def discover_materials(input_dir, case):
    """Explicit --pdf/--text wins; otherwise scan the input directory."""
    pdfs, texts = [], []
    for name in sorted(os.listdir(input_dir)) if os.path.isdir(input_dir) else []:
        p = os.path.join(input_dir, name)
        low = name.lower()
        if not os.path.isfile(p):
            continue
        if low.endswith(PDF_EXT):
            pdfs.append(p)
        elif low.endswith(TEXT_EXT) and low not in ('case.json',):
            texts.append(p)
    raw = case.get('raw') or {}
    for key in ('pdf', 'paper', 'material', 'materials', 'files', 'paths', 'source'):
        val = raw.get(key)
        items = val if isinstance(val, list) else [val]
        for it in items:
            if not isinstance(it, str):
                continue
            p = it if os.path.isabs(it) else os.path.join(input_dir, it)
            if os.path.isfile(p) and p not in pdfs + texts:
                (pdfs if p.lower().endswith(PDF_EXT) else texts).append(p)
    return pdfs, texts


# --------------------------------------------------------------------------- backends
def parse_pdf(pdf, out_dir, max_pages=0):
    """Layout-aware parse via the bundled pdf_outline.py (pymupdf -> pdfplumber -> pypdf)."""
    os.makedirs(out_dir, exist_ok=True)
    blocks_path = os.path.join(out_dir, 'blocks.json')
    if os.path.exists(blocks_path):
        doc = read_json(blocks_path)
        if doc and doc.get('blocks'):
            return doc, None
    try:
        import pdf_outline
        ns = SimpleNamespace(pdf=pdf, out=out_dir, ocr='auto', max_pages=max_pages, json=False)
        rc = pdf_outline.run(ns)
        doc = read_json(blocks_path)
        if doc and doc.get('blocks'):
            return doc, (None if rc == 0 else f'pdf_outline rc={rc}')
        return None, f'pdf_outline produced no blocks (rc={rc})'
    except Exception as exc:                                   # pragma: no cover
        log(f'in-process parse failed ({exc!r}); retrying as subprocess')
        import subprocess
        cmd = [sys.executable, os.path.join(HERE, 'pdf_outline.py'), '--pdf', pdf, '--out', out_dir]
        if max_pages:
            cmd += ['--max-pages', str(max_pages)]
        try:
            subprocess.run(cmd, check=False, timeout=900)
        except Exception as exc2:
            return None, f'subprocess parse failed: {exc2!r}'
        doc = read_json(blocks_path)
        if doc and doc.get('blocks'):
            return doc, None
        return None, 'no blocks after fallback parse'


def parse_with_cli(pdf):
    """Last resort when no Python PDF backend is importable: the image's own PDF
    text tool (pdftotext from poppler, or mutool from mupdf). Paragraph layout is
    reconstructed from blank lines and form feeds; bbox is unavailable, so the
    locator degrades to a page number and the result says so."""
    import shutil
    import subprocess
    cmd, kind = None, None
    if shutil.which('pdftotext'):
        cmd, kind = ['pdftotext', '-layout', '-enc', 'UTF-8', pdf, '-'], 'pdftotext'
    elif shutil.which('mutool'):
        cmd, kind = ['mutool', 'draw', '-F', 'txt', pdf], 'mutool'
    if not cmd:
        return None, 'no PDF backend and no pdftotext/mutool on PATH'
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=300)
        text = out.stdout.decode('utf-8', 'replace')
        if not text.strip():
            return None, f'{kind} produced no text (no text layer?)'
    except Exception as exc:
        return None, f'{kind} failed: {exc!r}'
    pages = text.split('\x0c')
    blocks = []
    for pno, page in enumerate(pages, 1):
        if not page.strip():
            continue
        for para in re.split(r'\n\s*\n', page):
            para = ' '.join(line.strip() for line in para.splitlines() if line.strip())
            if not para:
                continue
            blocks.append({'type': 'body', 'text': para, 'page': pno, 'column': 'full',
                           'bbox': None, 'locator': f'p.{pno} ({kind}, no bbox)',
                           'source': kind})
    if blocks:
        blocks[0]['type'] = 'title'
    return {'schema': 'pdfoutline/blocks/v1', 'status': 'partial',
            'source': {'path': pdf, 'pages': len(pages), 'pages_read': len(pages),
                       'backend': kind, 'sha256': ''},
            'layout': {'columns': 1, 'columns_by_page': [1], 'gutters': [],
                       'body_font_size': None, 'page_size': None},
            'blocks': blocks, 'tables': [], 'formulas': [], 'figure_captions': [],
            'uncertainties': [{'kind': 'degraded_backend',
                               'reason': f'{kind}: no bbox/columns; paragraph split by blank lines'}]}, None


def parse_text(path):
    """Minimal paragraph model for a text/Markdown copy (no layout, page=1)."""
    with open(path, encoding='utf-8', errors='replace') as fh:
        text = fh.read()
    lines = text.splitlines()
    blocks, buf, start_line = [], [], 1

    def flush():
        nonlocal buf, start_line
        if not buf:
            return
        joined = ' '.join(x.strip() for x in buf).strip()
        if joined:
            blocks.append({'type': 'body', 'text': joined, 'page': 1, 'column': 'full',
                           'bbox': None, 'locator': f'text line {start_line}',
                           'source': 'text-layer'})
        buf = []

    in_refs = False
    for i, raw in enumerate(lines, 1):
        line = raw.rstrip()
        if not line.strip():
            flush()
            continue
        if not buf:
            start_line = i
        m = re.match(r'^(#{1,6})\s+(.*)$', line)
        if m:
            flush()
            lvl = len(m.group(1))
            blocks.append({'type': 'heading', 'text': m.group(2).strip(), 'page': 1,
                           'column': 'full', 'bbox': None, 'locator': f'text line {i}',
                           'heading_level': lvl, 'source': 'text-layer'})
            continue
        if i == 1 or (len(blocks) == 0 and buf and not any(b['type'] == 'title' for b in blocks)):
            pass
        if REF_HEADING.match(line) and len(line) < 40:
            flush()
            in_refs = True
            blocks.append({'type': 'heading', 'text': line.strip(), 'page': 1, 'column': 'full',
                           'bbox': None, 'locator': f'text line {i}', 'heading_level': 1,
                           'source': 'text-layer'})
            continue
        if ABSTRACT_HEADING.match(line) and len(line) < 40:
            flush()
            blocks.append({'type': 'heading', 'text': line.strip(), 'page': 1, 'column': 'full',
                           'bbox': None, 'locator': f'text line {i}', 'heading_level': 1,
                           'source': 'text-layer'})
            continue
        if re.match(r'^\s*(Figure|Fig\.|Table|Scheme|Algorithm)\s*\d', line, re.I):
            flush()
            blocks.append({'type': 'caption', 'text': line.strip(), 'page': 1, 'column': 'full',
                           'bbox': None, 'locator': f'text line {i}', 'source': 'text-layer'})
            continue
        if in_refs:
            flush()
            blocks.append({'type': 'reference', 'text': line.strip(), 'page': 1, 'column': 'full',
                           'bbox': None, 'locator': f'text line {i}', 'source': 'text-layer'})
            continue
        buf.append(line)
    flush()
    if blocks:
        if blocks[0]['type'] == 'body':
            blocks[0]['type'] = 'title'
        elif blocks[0]['type'] == 'heading' and int(blocks[0].get('heading_level') or 1) == 1:
            blocks[0]['type'] = 'title'
    return {'schema': 'pdfoutline/blocks/v1', 'status': 'ok',
            'source': {'path': path, 'pages': 1, 'pages_read': 1, 'backend': 'text', 'sha256': ''},
            'layout': {'columns': 1, 'columns_by_page': [1], 'gutters': [], 'body_font_size': None,
                       'page_size': None},
            'blocks': blocks, 'tables': [], 'formulas': [], 'figure_captions': [],
            'uncertainties': []}


# --------------------------------------------------------------------------- units
def _ends_mergeable(text):
    """A paragraph continues if the previous block does not look finished."""
    t = (text or '').rstrip()
    if not t:
        return False
    if t[-1] in '-\u2010\u2011':
        return True
    while t and t[-1] in '"\')]\u201d\u2019':
        t = t[:-1].rstrip()
    if not t:
        return False
    if t[-1] in '.!?\u3002\uff01\uff1f':
        return False
    # a colon / semicolon / comma at the very end usually introduces a list or a
    # continuation that the layout engine split; it is safe to rejoin when the
    # next block continues the sentence (checked by the caller)
    return True


def _starts_continuation(text):
    t = (text or '').lstrip()
    if not t:
        return False
    if t[0].islower():
        return True
    if t[0] in ',;:)\u3002\uff0c\uff1b':
        return True
    return False


def merge_units(blocks, doc):
    """Walk reading-order blocks and produce paragraph units with continuation merges."""
    raw = []
    for b in blocks:
        kind = KIND_BY_TYPE.get(b.get('type'), 'body')
        if kind in ('header', 'footer', 'figure_label'):
            continue
        raw.append((kind, b))

    # front matter: before the first abstract / heading, page-1 text that is a
    # name, affiliation, e-mail or licence line is author metadata, not prose.
    # It is kept (a reviewer may want it) but is never counted as a paragraph to
    # translate, otherwise coverage would look worse than the paper really is.
    first_body_prose = None
    for i, (kind, b) in enumerate(raw):
        if kind in ('abstract', 'heading'):
            first_body_prose = i
            break
    LICENSE_RE = re.compile(r'(permission|copyright|\u00a9|granted|licen[cs]e|'
                            r'provided proper attribution|all rights reserved|arXiv)', re.I)
    units = []
    meta_buf = []
    for i, (kind, b) in enumerate(raw):
        page = b.get('page') or 1
        txt = (b.get('text') or '')
        before_prose = first_body_prose is None or i < first_body_prose
        short = len(txt.split()) <= 14
        if (kind == 'body' and page == 1 and before_prose
                and (short or LICENSE_RE.search(txt))):
            meta_buf.append(b)
            continue
        units.append([kind, b])
    if meta_buf:
        units.insert(0, ['meta', {'type': 'authors',
                                  'text': ' '.join(x['text'] for x in meta_buf if x.get('text')),
                                  'page': 1, 'pages': [1],
                                  'locator': 'p.1 (author/affiliation block)',
                                  'source': meta_buf[0].get('source', 'text-layer'),
                                  'bbox': None}])

    merged = []
    merge_notes = []
    for kind, b in units:
        if merged and kind == 'body':
            prev = merged[-1]
            prev_pages = prev.get('pages') or [prev.get('page')]
            same_or_next = (b.get('page') or 1) in (prev_pages[-1], prev_pages[-1] + 1)
            prev_words = len((prev.get('text') or '').split())
            cur_txt = b.get('text') or ''
            cur_words = len(cur_txt.split())
            cur_low = cur_txt.lstrip()
            # A continuation merge must look like one sentence split by layout, not a
            # caption / footnote / table fragment glued onto a paragraph. Be conservative:
            # splitting is recoverable by a reader, a wrong merge is not.
            looks_continuation = (cur_low[:1].islower()
                                  or (cur_low[:1] in ',;)' and cur_words >= 6)
                                  or (prev.get('text') or '').rstrip().endswith(('-', '\u2010')))
            not_marker = not re.match(r'(?i)(figure|fig\.|table|scheme|algorithm|http|www|doi|'
                                      r'appendix|supplementary|\u00a9|\*|\u2020|\u2021)', cur_low)
            within_budget = (prev_words + cur_words) <= 420
            if (prev['kind'] in ('body', 'abstract') and same_or_next
                    and prev_words >= 6 and cur_words >= 4 and within_budget
                    and looks_continuation and not_marker
                    and _ends_mergeable(prev['text'])):
                prev['text'] = (prev['text'].rstrip() + ' ' + b['text'].strip()).strip()
                pages = list(prev_pages)
                if (b.get('page') or 1) not in pages:
                    pages.append(b.get('page') or 1)
                prev['pages'] = pages
                prev['source_blocks'].append(b.get('id'))
                merge_notes.append({'unit_index': len(merged) - 1,
                                    'reason': 'sentence continues across '
                                    + ('page break' if (b.get('page') or 1) not in prev_pages
                                       else 'column break'),
                                    'pages': pages})
                continue
        merged.append({'kind': kind, 'blocks': [b], 'text': (b.get('text') or '').strip(),
                       'page': b.get('page') or 1, 'pages': [b.get('page') or 1],
                       'column': b.get('column') or 'full',
                       'locator': b.get('locator') or f"p.{b.get('page') or 1}",
                       'source_blocks': [b.get('id')],
                       'heading_level': b.get('heading_level'),
                       'caption_label': b.get('caption_label'),
                       'caption_number': b.get('caption_number'),
                       'formula_number': b.get('formula_number'),
                       'rich_text': b.get('rich_text'),
                       'source': b.get('source')})

    # footnote text is frequently split into several astral blocks that the
    # column reader interleaves; cluster them per page so they are not read as
    # twenty separate paragraphs (they stay optional, never counted for coverage)
    clustered = []
    for u in merged:
        starts_low = _starts_continuation(u['text']) or u['text'].lstrip().startswith('*')
        is_frag = u['kind'] == 'body' and starts_low and u['word_count'] if False else (
            u['kind'] == 'body' and starts_low)
        frag_marker = re.match(r'(?i)(figure|fig\.|table|scheme|algorithm)', u['text'].lstrip())
        # a paragraph can be interrupted by an inline element (a figure caption
        # between the two columns) and continue as a lower-case fragment; re-attach
        # it to the last unfinished prose unit before treating it as a footnote
        if is_frag and not frag_marker and clustered and len(u['text'].split()) >= 4:
            last_prose = next((c for c in reversed(clustered)
                               if c['kind'] in ('body', 'abstract')), None)
            if (last_prose is not None and last_prose['page'] == u['page']
                    and _ends_mergeable(last_prose['text'])
                    and (len(last_prose['text'].split()) + len(u['text'].split())) <= 420):
                last_prose['text'] = (last_prose['text'].rstrip() + ' ' + u['text'].lstrip()).strip()
                last_prose['source_blocks'].extend(u['source_blocks'])
                merge_notes.append({'unit_index': clustered.index(last_prose),
                                    'reason': 'sentence continues past an inline element '
                                              '(caption/figure) on the same page',
                                    'pages': last_prose['pages']})
                continue
        cand = (u['kind'] == 'footnote' or is_frag) and not frag_marker
        if clustered and cand:
            prev = clustered[-1]
            same_page = u['page'] == prev['pages'][-1]   # a footnote belongs to one page
            joinable = (prev['kind'] == 'footnote'
                        or (is_frag and _ends_mergeable(prev['text'])))
            if same_page and joinable:
                prev['text'] = (prev['text'].rstrip() + ' ' + u['text'].lstrip()).strip()
                if u['page'] not in prev['pages']:
                    prev['pages'].append(u['page'])
                prev['source_blocks'].extend(u['source_blocks'])
                if prev['kind'] != 'footnote':
                    prev['kind'] = 'footnote'
                continue
        if is_frag and u['kind'] == 'body':
            u = dict(u, kind='footnote')
        clustered.append(u)
    merged = clustered

    # attach section path + reference mode
    section_stack = []
    in_refs = False
    for i, u in enumerate(merged):
        if u['kind'] == 'heading':
            title = re.sub(r'^\s*\d+(?:\.\d+)*\.?\s*', '', u['text']).strip()
            lvl = int(u.get('heading_level') or (u['text'].count('.') + 1) or 1)
            section_stack = section_stack[:max(0, lvl - 1)] + [title]
            if REF_HEADING.match(u['text']):
                in_refs = True
        u['section'] = ' › '.join([s for s in section_stack if s])
        if in_refs and u['kind'] == 'body':
            u['kind'] = 'reference'
        if u['kind'] == 'body' and not u['text']:
            u['kind'] = 'empty'
    return merged, merge_notes


def _bbox_union(blocks):
    boxes = [b.get('bbox') for b in blocks if isinstance(b.get('bbox'), (list, tuple))]
    if not boxes:
        return None
    xs0 = [min(x[0], x[2]) for x in boxes]
    ys0 = [min(x[1], x[3]) for x in boxes]
    xs1 = [max(x[0], x[2]) for x in boxes]
    ys1 = [max(x[1], x[3]) for x in boxes]
    return [round(min(xs0), 1), round(min(ys0), 1), round(max(xs1), 1), round(max(ys1), 1)]


def finalize_units(merged, doc, prefix=''):
    """Add ids, protected tokens, priorities, translation requirements."""
    tables_by_block = {}
    for t in doc.get('tables') or []:
        tables_by_block[(t.get('page'), t.get('id') or t.get('caption_id'))] = t
    tables_by_id = {t.get('id'): t for t in doc.get('tables') or []}
    out = []
    for i, u in enumerate(merged, 1):
        pid = f'{prefix}U{i:04d}'
        text = u['text']
        tokens = ptok.extract(text)
        nums = [{'raw': r, 'norm': n} for r, n in ptok.numbers(text)]
        kind = u['kind']
        if not (text or '').strip():
            continue
        if kind == 'heading':
            text = re.sub(r'^(\d+(?:\.\d+)*)\s*([A-Za-z\u4e00-\u9fff])', r'\1 \2', text)
        table = None
        if kind == 'table':
            table = tables_by_id.get(u['source_blocks'][0]) or tables_by_block.get(
                (u['page'], u['source_blocks'][0]))
            if table:
                head = table.get('header') or []
                text = (u['text'] + ' || HEADER: ' + ' | '.join(str(c) for c in head)).strip()
        required = kind in REQUIRED_KINDS
        translate = kind not in ('meta', 'header', 'footer', 'figure_label', 'reference')
        if kind == 'formula':
            required, translate = False, False
        unit = {
            'pid': pid, 'order': i, 'kind': kind, 'section': u['section'],
            'page': u['page'], 'pages': u['pages'], 'column': u['column'],
            'bbox': _bbox_union(u['blocks']), 'locator': u['locator'],
            'source_blocks': [b for b in u['source_blocks'] if b],
            'text': text, 'char_len': len(text), 'word_count': len(text.split()),
            'translate': translate, 'required': required, 'priority': PRIORITY.get(kind, 5),
            'protected': [{'type': t['type'], 'text': t['text']} for t in tokens],
            'numbers': nums,
            'citations': [t['text'] for t in tokens if t['type'] == 'citation'],
            'xrefs': [t['text'] for t in tokens if t['type'] == 'xref'],
            'formulas': [t['text'] for t in tokens if t['type'] == 'formula'],
            'acronyms': [t['text'] for t in tokens if t['type'] == 'acronym'],
            'merge_note': None,
        }
        if u.get('heading_level'):
            unit['heading_level'] = u['heading_level']
        if u.get('caption_label'):
            unit['caption_label'] = u['caption_label']
            unit['caption_number'] = u.get('caption_number')
        if u.get('formula_number'):
            unit['formula_number'] = u['formula_number']
        if kind == 'formula':
            unit['rich_text'] = u.get('rich_text') or text
        if table:
            unit['table'] = {'number': table.get('number'), 'header': table.get('header'),
                             'rows': table.get('rows'), 'row_pages': table.get('row_pages'),
                             'spans_pages': table.get('spans_pages')}
            unit['required'] = True
            unit['translate'] = True
        flags = []
        low = (text or '').lstrip()
        if low and (low[0].islower() or low[0] in ',;)]'):
            flags.append('fragment')
        if kind == 'body' and re.match(r'^[*\u2020\u2021\u00a7\u00b6]', low or ''):
            flags.append('footnote_like')
        if flags and kind == 'body':
            unit['required'] = False
        unit['flags'] = flags
        if u.get('page') and u.get('pages') and len(u['pages']) > 1:
            unit['locator'] = f"p.{u['pages'][0]}-{u['pages'][-1]} " + str(u['locator'])
        out.append(unit)
    return out


def stats_of(units):
    by_kind = {}
    for u in units:
        by_kind[u['kind']] = by_kind.get(u['kind'], 0) + 1
    return {
        'units': len(units),
        'required': sum(1 for u in units if u['required']),
        'translatable': sum(1 for u in units if u['translate']),
        'by_kind': by_kind,
        'cross_page_units': sum(1 for u in units if len(u.get('pages') or []) > 1),
        'protected_tokens': sum(len(u['protected']) for u in units),
        'numbers': sum(len(u['numbers']) for u in units),
        'citations': sum(len(u['citations']) for u in units),
        'xrefs': sum(len(u['xrefs']) for u in units),
        'char_total': sum(u['char_len'] for u in units),
        'word_total': sum(u['word_count'] for u in units),
    }


def detect_language(units):
    sample = ' '.join(u['text'] for u in units)[:20000]
    cjk = len(CJK_RE.findall(sample))
    latin = len(re.findall(r'[A-Za-z]', sample))
    if cjk > latin * 0.15:
        return 'zh' if cjk >= latin else 'mixed'
    return 'en'


def render_units_md(units, material):
    buf = ['# Translation units', '',
           f"- source: `{material.get('path')}`",
           f"- backend: {material.get('backend')}; pages read: {material.get('pages_read')}",
           '', 'Each unit is one paragraph (or one caption / table / formula). Translate every',
           'unit whose `translate` is true; ids must be kept. Protected tokens are listed as',
           '`type:text` and must be preserved verbatim in the translation.', '']
    for u in units:
        head = (f"## {u['pid']} · {u['kind']} · p.{(u.get('pages') or [u['page']])[0]}"
                f"{'-' + str(u['pages'][-1]) if len(u.get('pages') or []) > 1 else ''}")
        if u.get('section'):
            head += f" · {u['section']}"
        buf.append(head)
        flags = []
        if not u['translate']:
            flags.append('keep-verbatim')
        if u['required']:
            flags.append('required')
        if u.get('merge_note'):
            flags.append('merged')
        buf.append(f"*{', '.join(flags) or 'optional'}* · locator `{u['locator']}`")
        buf.append('')
        buf.append('> ' + (u['text'] or '').replace('\n', ' '))
        if u['protected']:
            buf.append('')
            buf.append('- protected: ' + '; '.join(f"{t['type']}:{t['text']}" for t in u['protected'][:40]))
        buf.append('')
    return '\n'.join(buf)


# --------------------------------------------------------------------------- main
def run(args):
    import datetime
    t_start = datetime.datetime.now()
    input_dir = args.input
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    case = load_case(input_dir, args.case)
    provided_glossary, gl_notes = load_provided_glossary(input_dir, case.get('raw') or {})
    if provided_glossary['terms']:
        write_json(os.path.join(out_dir, 'glossary_provided.json'), provided_glossary)
        log(f'provided glossary: {len(provided_glossary["terms"])} terms')
    pdfs, texts = discover_materials(input_dir, case)
    if args.pdf:
        pdfs = [args.pdf]
    if args.text:
        texts = [args.text]
        pdfs = []
    materials, units, warnings = [], [], []

    if pdfs:
        for i, pdf in enumerate(pdfs):
            sub = os.path.join(out_dir, 'parse' if i == 0 else f'parse_{i}')
            doc, err = parse_pdf(pdf, sub, args.max_pages)
            if doc is None:
                doc, err2 = parse_with_cli(pdf)
                if doc is None:
                    warnings.append({'kind': 'parse_failed', 'path': pdf,
                                     'reason': f'{err}; {err2}'})
                    continue
                warnings.append({'kind': 'degraded_backend', 'path': pdf, 'reason': err2})
            merged, merge_notes = merge_units(doc['blocks'], doc)
            prefix = '' if len(pdfs) == 1 else f'D{i + 1}_'
            us = finalize_units(merged, doc, prefix)
            for note in merge_notes:
                idx = note.get('unit_index')
                if isinstance(idx, int) and 0 <= idx < len(us):
                    note['unit'] = us[idx]['pid']
                    us[idx]['merge_note'] = note
            units.extend(us)
            materials.append({'path': pdf, 'backend': doc['source'].get('backend'),
                              'pages': doc['source'].get('pages'),
                              'pages_read': doc['source'].get('pages_read'),
                              'sha256': doc['source'].get('sha256'),
                              'layout': doc.get('layout'),
                              'uncertainties': doc.get('uncertainties') or [],
                              'merge_notes': merge_notes,
                              'blocks': len(doc['blocks']), 'units': len(us)})
    elif texts:
        for i, tp in enumerate(texts):
            doc = parse_text(tp)
            merged, merge_notes = merge_units(doc['blocks'], doc)
            prefix = '' if len(texts) == 1 else f'D{i + 1}_'
            units.extend(finalize_units(merged, doc, prefix))
            materials.append({'path': tp, 'backend': 'text', 'pages': 1, 'pages_read': 1,
                              'sha256': sha256_file(tp) if os.path.isfile(tp) else '',
                              'layout': doc['layout'], 'uncertainties': [],
                              'merge_notes': merge_notes, 'blocks': len(doc['blocks']),
                              'units': len(units)})
    else:
        warnings.append({'kind': 'no_material',
                         'reason': f'no PDF or text file found under {input_dir}'})

    # ordering and ids are document order; re-number after multi-doc concatenation
    for i, u in enumerate(units, 1):
        u['order'] = i
    stats = stats_of(units)
    src_lang = detect_language(units)
    raw_case = case.get('raw') or {}
    target_lang = (raw_case.get('target_language') or raw_case.get('target_lang')
                   or raw_case.get('output_language') or raw_case.get('to'))
    if not target_lang:
        target_lang = 'zh' if src_lang == 'en' else ('en' if src_lang == 'zh' else 'zh')

    result = {
        'schema': SCHEMA,
        'case_id': case.get('case_id'),
        'case_path': case.get('path'),
        'task': raw_case.get('task'),
        'source_language': src_lang,
        'target_language': target_lang,
        'material': materials,
        'layout_note': ('paragraphs split by a page/column break are merged and record all '
                        'pages in units[].pages'),
        'stats': stats,
        'provided_glossary': {'count': len(provided_glossary['terms']),
                              'path': 'glossary_provided.json' if provided_glossary['terms'] else None},
        'uncertainties': warnings + gl_notes + [u for m in materials for u in (m.get('uncertainties') or [])],
        'units': units,
    }
    write_json(os.path.join(out_dir, 'units.json'), result)
    with open(os.path.join(out_dir, 'units.md'), 'w', encoding='utf-8') as fh:
        fh.write(render_units_md(units, materials[0] if materials else {}))
    write_json(os.path.join(out_dir, 'material_index.json'),
               {'case_id': case.get('case_id'), 'materials': materials, 'warnings': warnings})
    _run_meta_update(out_dir, 'extract',
                     started=t_start.isoformat(timespec='seconds'),
                     seconds=(datetime.datetime.now() - t_start).total_seconds(),
                     extra={'units': stats['units'], 'blocks': sum(m.get('blocks') or 0
                                                                   for m in materials)})
    summary = {'status': 'ok' if units else 'failed', 'units': stats['units'],
               'required': stats['required'], 'by_kind': stats['by_kind'],
               'cross_page': stats['cross_page_units'], 'out': out_dir,
               'source_language': src_lang, 'target_language': target_lang,
               'warnings': len(warnings)}
    log('EXTRACT ' + json.dumps(summary, ensure_ascii=False))
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    return 0 if units else 4


def main(argv=None):
    ap = argparse.ArgumentParser(description='Build paragraph translation units from a paper.')
    ap.add_argument('--input', default='/input', help='input dir with case.json + material')
    ap.add_argument('--case', default=None, help='explicit case.json path')
    ap.add_argument('--pdf', default=None, help='explicit PDF path')
    ap.add_argument('--text', default=None, help='explicit text/Markdown path')
    ap.add_argument('--out', default='/app/work', help='work dir (default /app/work)')
    ap.add_argument('--max-pages', type=int, default=0)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    try:
        return run(args)
    except Exception:
        traceback.print_exc()
        return 3


if __name__ == '__main__':
    sys.exit(main())
