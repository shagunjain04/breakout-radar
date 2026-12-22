"""breakout-radar logs App Store top charts so breakout consumer apps can be spotted early."""

import sys

__version__ = "0.5.1"

MIN_PYTHON = (3, 11)

# This check must stay readable by old interpreters, so it uses no newer syntax.
if sys.version_info < MIN_PYTHON:
    raise SystemExit(
        "breakout-radar needs Python {}.{} or newer, but this is Python {}.{}. "
        "Run `make setup`, which finds or installs a suitable Python, "
        "or install one from python.org.".format(*MIN_PYTHON, *sys.version_info[:2])
    )
