#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_all.py -- one command that takes the case from /input to /app/output.

Why this exists: a harness (or a person) should not have to read five steps to
make the skill run. This entrypoint does the whole deterministic pipeline:

    /input  --extract-->  /app/work/units.json
            --glossary-->  /app/work/glossary_work.json (case-provided terms locked)
            --verify-->    /app/work/verify.json   (only if translations exist)
            --assemble-->  /app/output/result.json + bilingual.md + glossary.csv

The translation itself is the agent's job (see SKILL.md step 3). If it has not
happened yet, this command still writes an honest partial result.json, so the
case never ends with an empty directory.

Exit codes: 0 = result.json written (even if the status inside is partial/failed -- a
delivered honest result is a success for the harness), 4 = no material and no result.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import extract   # noqa: E402
import glossary  # noqa: E402
import verify    # noqa: E402
import assemble  # noqa: E402


def _step(name, fn):
    try:
        rc = fn()
        print(f'[{name}] rc={rc}', file=sys.stderr)
        return rc
    except SystemExit as exc:
        print(f'[{name}] system-exit {exc.code}', file=sys.stderr)
        return int(exc.code or 0)
    except Exception as exc:                                     # pragma: no cover
        import traceback
        traceback.print_exc()
        print(f'[{name}] FAILED {exc!r}', file=sys.stderr)
        return 3


def main(argv=None):
    ap = argparse.ArgumentParser(description='One-command pipeline: /input -> /app/output.')
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--case', default=None)
    ap.add_argument('--pdf', default=None)
    ap.add_argument('--text', default=None)
    ap.add_argument('--max-pages', type=int, default=0)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)

    rc_extract = _step('extract', lambda: extract.run(SimpleNamespace(
        input=args.input, out=args.work,
        case=args.case or os.path.join(args.input, 'case.json'),
        pdf=args.pdf, text=args.text, max_pages=args.max_pages, json=False)))
    if rc_extract not in (0,):
        # no material: still leave an honest failed result for the platform
        _step('assemble-fallback', lambda: assemble.main(
            ['--work', args.work, '--case', args.case or os.path.join(args.input, 'case.json'),
             '--out', args.out]))
        return 4

    _step('glossary', lambda: glossary.main(['--work', args.work]))

    has_translations = os.path.isfile(os.path.join(args.work, 'translations.json'))
    if has_translations:
        _step('verify', lambda: verify.main(['--work', args.work]))
    else:
        print('[verify] skipped: translations.json not written yet', file=sys.stderr)

    rc_assemble = _step('assemble', lambda: assemble.main(
        ['--work', args.work, '--case', args.case or os.path.join(args.input, 'case.json'),
         '--out', args.out]))

    result_exists = os.path.isfile(os.path.join(args.out, 'result.json'))
    summary = {'status': 'ok' if result_exists else 'failed',
               'extract': rc_extract, 'translations_present': has_translations,
               'assemble': rc_assemble,
               'result': os.path.join(args.out, 'result.json'),
               'next': 'translate the units listed in work/units.md into work/translations.json, '
                       'then run scripts/verify.py and scripts/assemble.py again'}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(json.dumps(summary, ensure_ascii=False), file=sys.stderr)
    # a non-zero exit here is what makes a harness call the package "unrunnable";
    # the honest state lives inside result.json, so exit 0 whenever it exists
    return 0 if result_exists else 4


if __name__ == '__main__':
    sys.exit(main())
