#!/usr/bin/env python3
"""Provision a long-lived isolated project on the machine hosting the console."""
import argparse
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from main import data_dir
from store import Problem, Store


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-project")
    create.add_argument("project_id", help="Project ID; ASCII letters, digits, dot, hyphen, underscore")
    create.add_argument("--token-file", required=True, type=Path, help="New owner-only file outside the public directory")
    args = parser.parse_args()
    static_dir = Path(__file__).resolve().parents[1] / "public"
    path = args.token_file.expanduser().resolve()
    if static_dir == path or static_dir in path.parents:
        parser.error("Choose a file outside the public directory")
    try:
        store = Store(data_dir())
        with path.open("x", encoding="utf-8") as output:
            try:
                token = "adp_" + secrets.token_urlsafe(32)
                output.write(token + "\n")
                output.flush()
                os.fsync(output.fileno())
                store.create_project(args.project_id, token=token)
            except Exception:
                path.unlink()
                raise
    except (Problem, OSError) as err:
        parser.exit(1, str(err) + "\n")
    print("Project %s created. The token is in the requested file." % args.project_id)


if __name__ == "__main__":
    main()
