"""Dry run only. Read Git snapshots and print a JSON manifest."""

import argparse
import csv
import json
import subprocess
from hashlib import sha256
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from ingestion.validation import Source, summarize

CONFIG = Path(__file__).resolve().parents[2] / "config" / "sources.yml"


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


def resolve_snapshot(repo: Path, ref: str, sources: dict[str, Source]) -> str:
    # Pin the commit once so a moving branch cannot mix two versions in a batch.
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    commit = commit.decode().strip()
    tree = git(repo, "ls-tree", "-r", "--full-tree", "--name-only", "-z", commit)
    found = {
        path.removeprefix("datasets/")
        for path in tree.decode().split("\0")
        if path.startswith("datasets/") and path.lower().endswith(".csv")
    }
    expected = set(sources)
    if found != expected:
        raise ValueError(
            f"{ref}: missing {sorted(expected - found)}, unexpected {sorted(found - expected)}"
        )
    return commit


def build_manifest(repo: Path, ref: str) -> dict:
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    sources = TypeAdapter(dict[str, Source]).validate_python(config)
    if not sources:
        raise ValueError("No CSV sources configured")

    current = resolve_snapshot(repo, ref, sources)
    files = []
    for path, source in sorted(sources.items()):
        data = git(repo, "cat-file", "blob", f"{current}:datasets/{path}")
        try:
            stats = summarize(data, source)
        except (ValueError, csv.Error) as error:
            raise ValueError(f"{path}: {error}") from error
        files.append({"path": path, **stats})

    # Identical bytes at the same paths give the same ID, even across Git commits.
    identity = [(file["path"], file["sha256"]) for file in files]
    batch_id = sha256(json.dumps(identity).encode()).hexdigest()
    return {
        "batch_id": batch_id,
        "source_commit": current,
        "total_rows": sum(file["rows"] for file in files),
        "files": files,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--ref", default="dataset")
    args = parser.parse_args()

    try:
        manifest = build_manifest(args.repo, args.ref)
    except (
        OSError,
        ValueError,
        yaml.YAMLError,
        subprocess.CalledProcessError,
    ) as error:
        parser.error(str(error))
    print(json.dumps(manifest, indent=2))
