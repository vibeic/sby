import os
import sys

# Make the fork's sbysrc/ importable as the `formalapps` package.
_SBYSRC = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "sbysrc"))
if _SBYSRC not in sys.path:
    sys.path.insert(0, _SBYSRC)

DESIGNS = os.path.join(os.path.dirname(__file__), "designs")


def design(name):
    return os.path.join(DESIGNS, name)
