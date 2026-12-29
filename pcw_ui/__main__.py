"""PCWEngine v3 unified launcher — two independent applications under one module name.

Usage::

    py -m pcw_ui                    # launcher home: new design / open craft / import JNO → design or flight
    py -m pcw_ui design [craft]     # designer: edits via core craft-serve, launches test flights
    py -m pcw_ui flight [craft]     # flight: runs a vehicle in the core simulation

Both apps share only pure helpers under ``pcw_ui`` (render, model, assets, input/layout stores,
shared QML).  Neither app instantiates the other's controller: the designer never creates an
``EngineDriver`` and the flight app never edits vehicles.
"""

from __future__ import annotations

import sys
from typing import List, Optional


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("design", "flight"):
        app = args.pop(0)
    elif args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    else:
        from .launcher import run_launcher

        return run_launcher(args)
    if app == "flight":
        from .flight.__main__ import main as flight_main
        return flight_main(args)
    from .design.__main__ import main as design_main
    return design_main(args)


if __name__ == "__main__":
    raise SystemExit(main())