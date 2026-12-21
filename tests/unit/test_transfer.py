"""Offline tests. No credentials, Azure operations or user data required."""

import json
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from azure.core.exceptions import ResourceNotFoundError

from ingestion import upload
from orchestration import transfer
from orchestration.definitions import MASTER, definitions


@pytest.fixture
def batch(monkeypatch, containers):
    data = b"id,name\r\n42,Example\r\n"
    monkeypatch.setattr(upload, "git", lambda *args: data)
    entry = {
        "path": "source_crm/example.csv",
        "size_bytes": len(data),
        "sha256": sha256(data).hexdigest(),
    }
    manifest = {
        "batch_id": "abc",
        "source_commit": "123",
        "files": [entry],
        "total_rows": 1,
    }
    return manifest, *containers


def test_manifest_is_last_and_replay_does_not_write(batch):
    manifest, landing, _ = batch
    assert upload.upload_batch(None, landing, manifest) == 1
    assert list(landing.blobs) == [
        "batches/abc/source_crm/example.csv",
        "batches/abc/manifest.json",
    ]
    assert json.loads(landing.blobs["batches/abc/manifest.json"]) == manifest
    landing.upload_blob = Mock(side_effect=AssertionError("unexpected rewrite"))
    assert upload.upload_batch(None, landing, manifest) == 0


def test_conflicting_blob_is_preserved_and_never_published(batch):
    manifest, landing, _ = batch
    landing.blobs["batches/abc/source_crm/example.csv"] = b"old"
    with pytest.raises(ValueError, match="Content mismatch"):
        upload.upload_batch(None, landing, manifest)
    assert list(landing.blobs.values()) == [b"old"]


def test_partial_upload_resumes(batch):
    manifest, landing, _ = batch
    upload.upload_batch(None, landing, manifest)
    del landing.blobs["batches/abc/manifest.json"]
    assert upload.upload_batch(None, landing, manifest) == 0
    assert upload.check_manifest(landing, manifest)


def test_missing_container_is_not_a_missing_file():
    container = Mock()
    error = ResourceNotFoundError()
    error.error_code = "ContainerNotFound"
    container.download_blob.side_effect = error
    with pytest.raises(ResourceNotFoundError):
        upload.read_blob(container, "x")


def test_definitions_have_binary_copy_and_blocking_child():
    resources = {
        name: obj.serialize()["properties"]
        for _, name, obj in definitions("testlake", 6)
    }
    assert len(resources) == 6
    assert resources["LS_ADLS_GEN2"]["typeProperties"] == {
        "url": "https://testlake.dfs.core.windows.net"
    }
    for layer in ["landing", "bronze"]:
        ds = resources[f"DS_{layer.upper()}_BINARY"]
        assert ds["type"] == "Binary"
        assert ds["typeProperties"]["location"]["fileSystem"] == layer
    copy = resources["PL_INGEST_FILE"]["activities"][0]["typeProperties"]
    assert copy["source"]["type"] == "BinarySource"
    assert copy["sink"]["type"] == "BinarySink"
    assert copy["validateDataConsistency"]
    lookup, check, loop = resources[MASTER]["activities"]
    assert lookup["typeProperties"]["dataset"]["referenceName"] == "DS_BATCH_MANIFEST"
    assert check["typeProperties"]["ifFalseActivities"][0]["type"] == "Fail"
    assert loop["typeProperties"]["activities"][0]["typeProperties"]["waitOnCompletion"]


def test_no_trigger_for_incomplete_or_already_verified_batch(batch):
    manifest, landing, bronze = batch
    client = Mock()
    with pytest.raises(ValueError, match="Landing"):
        transfer.run_batch(client, "rg", "adf", landing, bronze, manifest)
    upload.upload_batch(None, landing, manifest)
    bronze.blobs = landing.blobs.copy()
    transfer.run_batch(client, "rg", "adf", landing, bronze, manifest)
    client.pipelines.create_run.assert_not_called()


def test_verified_transfer_and_replay(batch):
    manifest, landing, bronze = batch
    upload.upload_batch(None, landing, manifest)
    client = Mock()
    client.pipelines.create_run.return_value.run_id = "run1"

    def fake_get(*args):
        bronze.blobs = {
            path: content
            for path, content in landing.blobs.items()
            if path.endswith(".csv")
        }
        return SimpleNamespace(
            pipeline_name=MASTER, parameters={"batch_id": "abc"}, status="Succeeded"
        )

    client.pipeline_runs.get.side_effect = fake_get
    for _ in range(2):
        transfer.run_batch(client, "rg", "adf", landing, bronze, manifest)
    client.pipelines.create_run.assert_called_once_with(
        "rg", "adf", MASTER, parameters={"batch_id": "abc"}, retry_total=0
    )
    assert len(bronze.blobs) == 1


def test_successful_status_still_requires_matching_bronze_data(batch):
    manifest, landing, bronze = batch
    client = Mock()
    client.pipeline_runs.get.return_value = SimpleNamespace(
        pipeline_name=MASTER, parameters={"batch_id": "abc"}, status="Succeeded"
    )
    with pytest.raises(ValueError, match="Missing Bronze"):
        transfer.run_batch(client, "rg", "adf", landing, bronze, manifest, "run1")
    client.pipelines.create_run.assert_not_called()


def test_failed_run_reports_activity(batch, capsys):
    manifest, landing, bronze = batch
    client = Mock()
    client.pipeline_runs.get.return_value = SimpleNamespace(
        pipeline_name=MASTER,
        parameters={"batch_id": "abc"},
        status="Failed",
        run_start=None,
    )
    client.activity_runs.query_by_pipeline_run.return_value.value = [
        SimpleNamespace(
            status="Failed",
            activity_name="CopyFile",
            error={"errorCode": "err1"},
            output={"pipelineRunId": "child1"},
        )
    ]
    with pytest.raises(RuntimeError, match="Failed"):
        transfer.run_batch(client, "rg", "adf", landing, bronze, manifest, "run1")
    assert "child1" in capsys.readouterr().out
