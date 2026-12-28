"""PCWTools — lightweight standard-library-only helper package for PCWEngine.

The authoritative engine stays pure Rust (pcw-core); this package only orchestrates the
headless binary: verification summaries, scenario export and a small JSON-lines protocol client.

Usage:
    python -m pcwtools verify
    python -m pcwtools summary
    python -m pcwtools export-scenarios
    python -m pcwtools demo-client --scenario scenarios/rocket_assembly_launch.json
Run with PYTHONPATH=tools (or from the tools/ directory).
"""

__version__ = "0.1.0"