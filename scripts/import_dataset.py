"""CLI script to import the official Twiggy Genie competition dataset into SQLite."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import import_dataset

if __name__ == "__main__":
    force = "--force" in sys.argv
    result = import_dataset(force=force)
    print(f"Dataset import result: {result}")
