"""Console version: python -m vinted_monitor (config.yaml + .env)."""
from __future__ import annotations

import sys

if "--solve-challenge" in sys.argv:          # child process that shows the «are you human?» window
    from vinted_monitor.solver import cli
    raise SystemExit(cli(sys.argv[sys.argv.index("--solve-challenge") + 1:]))

from vinted_monitor.app import main

if __name__ == "__main__":
    main()
