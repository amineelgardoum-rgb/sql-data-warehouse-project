"""Optional local integration check against a pinned Git snapshot, with in-memory storage."""

import os
from pathlib import Path

import pytest

from ingestion.ingest import build_manifest
from ingestion.upload import upload_batch
from orchestration.transfer import verified_count


@pytest.mark.skipif(
    not os.getenv("SNAPSHOT_REPO"),
    reason="Set SNAPSHOT_REPO to a local Git checkout with the dataset commit",
)
def test_reference_snapshot(containers):

    repo = Path(os.environ["SNAPSHOT_REPO"])
    manifest = build_manifest(repo, "60ff51b26886a094ce1cf7750c051c1461fdecaa")
    assert manifest["total_rows"] == 116294
    assert len(manifest["files"]) == 6
    landing, bronze = containers
    assert upload_batch(repo, landing, manifest) == 6
    assert len(landing.blobs) == 7
    assert upload_batch(repo, landing, manifest) == 0
    assert len(landing.blobs) == 7
    bronze.blobs = {
        name: raw for name, raw in landing.blobs.items() if name.endswith(".csv")
    }
    assert verified_count(bronze, manifest) == 6
    name = next(iter(bronze.blobs))
    bronze.blobs[name] = b"X" + bronze.blobs[name][1:]
    with pytest.raises(ValueError, match="Content mismatch"):
        verified_count(bronze, manifest)
