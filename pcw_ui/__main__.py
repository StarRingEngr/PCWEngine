"""PCWEngine entry point.

Default (v4):  py -m pcw_ui [craft.pcwcraft.json] [--mock] [--smoke ...]
    Single top-level window with an in-window page stack: home / design / flight.
    Design and flight pages own independent controllers sharing only the window shell.

Legacy v3 subcommands are preserved for compatibility:
    py -m pcw_ui design [craft]     # legacy standalone designer window
    py -m pcw_ui flight [craft]     # legacy standalone flight window
"""

from __future__ import annotations

import sys
from typing import List, Optional


def run_launcher(argv: Optional[List[str]] = None) -> int:
    """Compatibility export: legacy v3 launcher entry (v4 default uses the single-window shell)."""
    from .launcher import run_launcher as _legacy_run_launcher
    return _legacy_run_launcher(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("design", "flight"):
        app = args.pop(0)
        if app == "flight":
            from .flight.__main__ import main as flight_main
            return flight_main(args)
        from .design.__main__ import main as design_main
        return design_main(args)
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    from .v4.shell import run_app
    return run_app([sys.argv[0] if sys.argv else "pcw_ui"] + args)


if __name__ == "__main__":
    raise SystemExit(main())
