import os
import sys

# Make sure the repo root (where notification_engine.py lives) is importable
# regardless of the directory pytest is invoked from.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
