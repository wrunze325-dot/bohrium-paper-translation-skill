#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ptok.py -- protected tokens in a scientific source text.

A protected token is a span that must survive translation *verbatim* (or with a
declared, mechanically checkable equivalence): numbers, units, citations,
cross-references, formulas, chemical/biomedical identifiers, URLs/DOIs, code.

`extract` finds non-overlapping spans longest-first.  `normalize` maps surface
variants of a numeric token onto one comparison key, so "1,000" == "1000" and
"-3.2" == "\u22123.2" without pretending that different numbers are equal.

This module is used by extract.py (annotate units) and verify.py (check that the
translation still carries every token).  Both sides must use the same rules,
otherwise a "pass" would only be self-consistent.
"""
from __future__ import annotations

import re

# --------------------------------------------------------------------------- units
# Order matters: longer / more specific patterns first, so "Table 2" is claimed
# as a cross-reference before a bare number, and "[3,5]" before "[3]".
UNITS = (
    'mol|mmol|umol|nmol|kmol|mM|uM|nM|pM|M',            # molarity (M handled below)
    'kg|mg|ug|ng|pg|kDa|Da|g|kton|t',
    'km|cm|mm|um|nm|pm|m|ft|in',
    'kPa|MPa|GPa|Pa|eV|keV|MeV|GeV|TeV',
    'ms|us|ns|ps|min|h|s',
    'kHz|MHz|GHz|Hz|kW|mW|uW|W|kJ|mJ|J|kV|mV|V|mA|A|mA',
    'K|C|F',                                            # temperature (with degree)
    'L|mL|uL|nL|dL|ml|ul',
    'bp|kbp|kb|Mb|Gb|nt|cells|cell|samples|sample|replicates|patients|subjects',
    'rpm|g_force|Da',                                    # misc lab
    'dB|ppm|ppb|ppt|wt%|vol%|at%|mol%',
    'px|dpi|fps|nm',
)
_UNIT_ALT = '|'.join(sorted({u for part in UNITS for u in part.split('|') if u},
                            key=len, reverse=True))

PATTERNS = [
    # URL / DOI / email -- never translate, never renumber
    ('url', re.compile(r'https?://[^\s<>()\[\]{}"\']+', re.I)),
    ('doi', re.compile(r'\b(?:doi:\s*|https?://doi\.org/)?10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b', re.I)),
    ('email', re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')),
    # display / inline math: $...$, \[...\], \(...\), and TeX-ish runs
    ('formula', re.compile(r'\$\$?[^$]{1,200}\$\$?')),
    ('formula', re.compile(r'\\[\(\[](.{1,200}?)\\[\)\]]')),
    ('formula', re.compile(r'\b[A-Za-z][A-Za-z0-9_]{0,3}\s*=\s*(-?\d+(?:\.\d+)?'
                             r'|[A-Za-z][A-Za-z0-9_]{0,2}|[Α-ω])'
                             r'(?:\s*[-+*/^_\u2212±=]\s*[-+\dA-Za-z().^_Α-ω]{1,12}){0,4}', re.M)),
    # numbered equations / citations as they appear in running text
    ('citation', re.compile(r'\[(?:\d{1,4}(?:\s*[,\u2013-]\s*\d{1,4})*)\]')),
    ('citation', re.compile(r'\([A-Z][A-Za-z\-]+(?:\s+(?:and|&)\s+[A-Z][A-Za-z\-]+)?'
                            r'(?:\s+et\s+al\.?)?,?\s+\d{4}[a-z]?(?:[;,]\s*\d{4}[a-z]?)*\)')),
    # cross references (keep the number, translate the label)
    ('xref', re.compile(r'\b(?:Figs?\.|Figures?|Tables?|Tabs?\.|Eqs?\.|Equations?|'
                        r'Sections?|Secs?\.|Chapters?|Algorithms?|Listings?|Schemes?|'
                        r'Appendices|Appendix|Supplementary\s+(?:Fig|Table|Note|Section)s?)\s*'
                        r'\(?\d{1,3}[A-Za-z]?(?:\s*[-\u2013]\s*\d{1,3}[A-Za-z]?)?\)?', re.I)),
    ('number', re.compile(r'(?<![\w.])[\u2212+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w])')),
    ('number', re.compile(r'(?<![\w.])\d+(?:\.\d+)?(?:[eE][\u2212+-]?\d+)?'
                          r'(?:\s*(?:%|\u2030|\u00b1))?(?![\w])')),
    # chemical formula / SMILES-ish / isotope: H2O, CO2, C6H12O6, 13C
    ('chem', re.compile(r'\b(?:[A-Z][a-z]?\d{1,3}){2,}\b')),          # H2O CO2 C6H12O6
    ('chem', re.compile(r'\b[A-Z][a-z]\d*(?:[A-Z][a-z]?\d*)+\b')),    # NaCl MgSO4
    ('chem', re.compile(r'\b\d{1,3}[A-Z][a-z]?\b')),                   # 13C 15N
    # acronyms / gene / protein identifiers: >=2 capitals next to each other
    ('acronym', re.compile(r'\b[A-Z][A-Z0-9]{1,7}(?:s)?\b')),
    ('greek', re.compile(r'[\u0391-\u03c9\u2200-\u2207\u2211\u220f\u221a\u221e]')),
]

# A number followed by one of these is one token: "12.5 mM", "3 K", "20%".
_NUM_UNIT_RE = re.compile(
    r'(?<![\w.])([\u2212+-]?\d+(?:[.,]\d+)*(?:\s?[eE][\u2212+-]?\d+)?)'
    r'(\s?(?:%|\u2030|\u00b0?C|\u00b0|' + _UNIT_ALT + r'))(?![\w])'
)
_PURE_NUM_RE = re.compile(r'(?<![\w.])[\u2212+-]?\d+(?:[.,]\d+)*(?:\s?[eE][\u2212+-]?\d+)?(?![\w])')

_SENT_END = '.!?\u3002\uff01\uff1f'
_OPEN_QUOTES = '"\'([{\u201c\u2018\u300c\u300e'


def extract(text, max_tokens=200):
    """Return non-overlapping protected tokens, longest span first.

    Each token: {"type", "text", "start", "end"}.  Bare integers that are just
    list/heading numbering are still reported; verify.py decides what to require.
    """
    if not text:
        return []
    spans = []
    taken = [False] * len(text)
    candidates = []
    for kind, rx in PATTERNS:
        for m in rx.finditer(text):
            g = m.group(0)
            if not g.strip():
                continue
            # keep the unit with the number: expand a bare number over a following unit
            start, end = m.start(), m.end()
            candidates.append((end - start, kind, g, start, end))
    # number+unit as a single token has priority
    for m in _NUM_UNIT_RE.finditer(text):
        candidates.append((m.end() - m.start(), 'measure', m.group(0), m.start(), m.end()))
    candidates.sort(key=lambda c: (-c[0], c[3]))
    for _, kind, g, start, end in candidates:
        if any(taken[start:end]):
            continue
        for i in range(start, end):
            taken[i] = True
        spans.append({'type': kind, 'text': g, 'start': start, 'end': end})
        if len(spans) >= max_tokens:
            break
    spans.sort(key=lambda s: s['start'])
    return spans


def normalize(tok):
    """Comparison key for a protected token (not a semantic equivalence)."""
    s = tok
    s = s.replace('\u2212', '-').replace('\u2013', '-').replace('\u2014', '-')
    s = s.replace('\u00a0', ' ').replace('\u2009', ' ').replace('\u202f', ' ')
    s = re.sub(r'\s+', '', s)
    s = s.replace(',', '')                       # 1,000 -> 1000
    s = s.replace('\u2030', '%').replace('\uff05', '%')
    s = s.replace('\u00b0', '')
    s = s.lower()
    return s


def numbers(text):
    """Every numeric token with its raw and normalized form."""
    out = []
    for m in _NUM_UNIT_RE.finditer(text or ''):
        out.append((m.group(0).strip(), normalize(m.group(0))))
    if not out:
        for m in _PURE_NUM_RE.finditer(text or ''):
            out.append((m.group(0).strip(), normalize(m.group(0))))
    return out


def contains_token(target, token, number_tolerant=True):
    """True when `token` (or an accepted variant) appears in `target`."""
    if not target:
        return False
    if token in target:
        return True
    nt = normalize(token)
    if not nt:
        return True
    if nt in normalize(target):
        return True
    if number_tolerant:
        # a measure may legitimately drop the space: "12.5mM" vs "12.5 mM"
        n = _NUM_UNIT_RE.fullmatch(token.strip())
        if n:
            num = normalize(n.group(1))
            if num and num in normalize(target):
                return True
    return False


def is_sentence_end(text):
    t = (text or '').rstrip()
    if not t:
        return True
    if t[-1] in _SENT_END:
        return True
    # a trailing closing quote/bracket after a full stop still ends a sentence
    while t and t[-1] in '"\')]\u201d\u2019':
        t = t[:-1].rstrip()
    return bool(t) and t[-1] in _SENT_END


def starts_lower(text):
    for ch in text or '':
        if ch.strip() == '':
            continue
        return ch.islower()
    return False


if __name__ == '__main__':      # tiny self-demo, not part of the pipeline
    demo = ('The model uses N = 6 layers, 12.5 mM NaCl and 3 K; see Ref. [12], '
            'Table 2 and Eq. (3), doi:10.1000/xyz (Vaswani et al., 2017).')
    for t in extract(demo):
        print(t['type'], '|', t['text'], '|', normalize(t['text']))
    print('numbers:', numbers(demo))
