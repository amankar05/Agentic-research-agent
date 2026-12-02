"""Allow running the package via `python -m agent_cli`."""

import sys

from agent_cli.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
