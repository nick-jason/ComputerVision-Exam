"""Web backend helpers (hosted version): auth store + frame service."""

import os

# Frames wait while events are written: a dead network must not stall every
# database connection indefinitely (libpq reads this for all of them).
os.environ.setdefault("PGCONNECT_TIMEOUT", "5")
