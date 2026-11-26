"""Explicitly migrate a stopped app's old pipeline data without deleting it."""
import argparse
from pathlib import Path
from pipeline.scripts.workspace_migration import migrate_workspace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    result = migrate_workspace(args.source.absolute(), args.destination.absolute())
    print(f"Migrated and verified {result['files']} files. Source retained; backup manifest saved in the private destination.")


if __name__ == "__main__":
    main()
