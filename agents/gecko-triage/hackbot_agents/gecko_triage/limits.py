"""The step limit of each session and the cost limit of a run.

Apart from `config`, which can't be imported before the team is picked.
"""

import os
from pathlib import Path

from .teamconfig import load_limits

# `TURN_LIMITS_FILE` names another file, for example one with every limit at 0 for a
# local run.
LIMITS_FILE = Path(
    os.environ.get("TURN_LIMITS_FILE")
    or Path(__file__).parent / "shared" / "limits.toml"
)
LIMITS = load_limits(LIMITS_FILE)
