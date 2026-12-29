"""Compatibility entry ``py -m pcw_ui.smoke`` (v3).

The v2 single-window ``UiController`` evidence harness was dismantled in v3 (the designer and
the flight app are separate applications).  This module keeps the documented legacy command
working by routing to the v3 headless engine smoke (:mod:`pcw_ui.headless_smoke`) — the same
real ``pcw-headless serve`` protocol check that used to live behind this name.

    py -m pcw_ui.smoke --report reports/first_flight/auto_smoke.json

For the v3 Qt applications use:

    py -m pcw_ui.flight --smoke            # real-engine flight app smoke (JSON on stdout)
    py -m pcw_ui.design --smoke            # designer + craft-serve smoke
    py -m pcw_ui.evidence_v3 --out DIR     # full v3 first-flight evidence (screenshots + reports)
"""

from __future__ import annotations

import sys
from typing import List, Optional


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a in ("-h", "--help") for a in args):
        print(__doc__)
        return 0
    # legacy v2-only flags that no longer exist → explain the v3 replacements
    for legacy, repl in (("--ui-smoke", "py -m pcw_ui.flight --smoke"), ("--evidence-dir", "py -m pcw_ui.evidence_v3 --out <DIR>")):
        if legacy in args:
            print(f"{legacy} 属于 v2 单窗口界面，已在 v3 拆分为独立应用；请改用：{repl}", file=sys.stderr)
            return 2
    from .headless_smoke import main as headless_main

    return headless_main(args)


if __name__ == "__main__":
    raise SystemExit(main())