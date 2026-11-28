#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run.py -- package-root entrypoint for the paper-translate skill.

Delegates to scripts/run_all.py so a harness can call one obvious command:

    python3 run.py --input /input --work /app/work --out /app/output

Exit code 0 means result.json was written (read its "status" for completeness).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'scripts'))

from run_all import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
