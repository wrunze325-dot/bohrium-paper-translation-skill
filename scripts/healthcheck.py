#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""healthcheck.py -- print what this runtime can actually do, before translating.

A skill that silently depends on a missing library wastes the agent's budget.
This prints one JSON object: python version, the input directory inventory, every
PDF backend availability, OCR availability, and which scripts exist. Exit code is
0 when at least one PDF path is usable (or when there is no PDF to read).

Usage: python3 scripts/healthcheck.py [--input /input] [--work /app/work]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = ['extract.py', 'pdf_outline.py', 'po_tables.py', 'po_formulas.py', 'po_ocr.py',
           'ptok.py', 'glossary.py', 'verify.py', 'assemble.py', 'compare.py', 'selftest.py',
           'run_all.py']


def _module(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _cli(name):
    return shutil.which(name)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    args = ap.parse_args(argv)

    inputs = []
    if os.path.isdir(args.input):
        for name in sorted(os.listdir(args.input)):
            p = os.path.join(args.input, name)
            kind = 'dir' if os.path.isdir(p) else 'file'
            size = None if kind == 'dir' else os.path.getsize(p)
            inputs.append({'name': name, 'kind': kind, 'bytes': size})
    backends = {
        'pymupdf': _module('pymupdf') or _module('fitz'),
        'pdfplumber': _module('pdfplumber'),
        'pypdf': _module('pypdf'),
        'pdftotext': bool(_cli('pdftotext')),
        'mutool': bool(_cli('mutool')),
        'tesseract': bool(_cli('tesseract')),
        'pytesseract': _module('pytesseract'),
    }
    scripts = {s: os.path.isfile(os.path.join(HERE, s)) for s in SCRIPTS}
    usable_pdf = backends['pymupdf'] or backends['pdfplumber'] or backends['pypdf'] \
        or backends['pdftotext'] or backends['mutool']
    has_pdf = any(x['name'].lower().endswith('.pdf') for x in inputs)
    report = {
        'python': sys.version.split()[0],
        'executable': sys.executable,
        'cwd': os.getcwd(),
        'input_dir': args.input,
        'work_dir': args.work,
        'inputs': inputs,
        'has_pdf': has_pdf,
        'pdf_backends': backends,
        'pdf_pipeline_usable': bool(usable_pdf),
        'scripts_present': scripts,
        'scripts_ok': all(scripts.values()),
        'note': ('with no usable PDF backend, provide a text copy via --text or extract the '
                 'text with the environment\'s own PDF tool before translating'),
    }
    ok = bool(usable_pdf) or not has_pdf
    report['ok'] = ok
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
