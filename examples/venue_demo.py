#!/usr/bin/env python3
"""Live venue acceptance demo for the 甲/乙 shared-screen scenario.

Run from the repository root (no third-party deps)::

    python3 examples/venue_demo.py

It registers hint sheets for the two activity zones, drives real station
deliveries, validates the private device and host grants, selects legal frames
under the audience boundary, performs a real public + private display, withdraws
the screens and serves party read-back.  It also runs the two controlled axes
(material-only change, audience-scope-only change) and the permission probes.

Exits non-zero if any acceptance check fails.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hintdesk.venue import run_demo  # noqa: E402


def main() -> int:
    report = run_demo(verbose=True)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
