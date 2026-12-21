"""Deploy, upload, run and verify independently. No writes without an explicit command."""

import argparse
import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from azure.core.exceptions import AzureError
from azure.identity import DefaultAzureCredential
from azure.mgmt.datafactory import DataFactoryManagementClient
from azure.mgmt.datafactory.models import RunFilterParameters

from ingestion.ingest import CONFIG, build_manifest
from ingestion.upload import check_manifest, storage, upload_batch, verify_file
from orchestration.definitions import MASTER, definitions


def log(event: str, **fields) -> None:
    print(json.dumps({"event": event, **fields}), flush=True)


def deploy(client, group: str, factory: str, account: str) -> None:
    expected = len(yaml.safe_load(CONFIG.read_text(encoding="utf-8")))
    for kind, name, resource in definitions(account, expected):
        operations = getattr(client, kind)
        operations.create_or_update(group, factory, name, resource)
        log("deployed", name=name)


def wait_for_run(client, group: str, factory: str, run_id: str, batch: str) -> None:
    deadline = time.monotonic() + 1800
    last_status = None
    while time.monotonic() < deadline:
        run = client.pipeline_runs.get(group, factory, run_id)
        if (
            run.pipeline_name != MASTER
            or (run.parameters or {}).get("batch_id") != batch
        ):
            raise ValueError("Run does not match this batch and pipeline")
        if run.status != last_status:
            log("adf_run", run_id=run_id, status=run.status, batch_id=batch)
            last_status = run.status
        if run.status == "Succeeded":
            return
        if run.status in ("Failed", "Cancelled", "Canceled"):
            now = datetime.now(UTC)
            window = RunFilterParameters(
                last_updated_after=(run.run_start or now) - timedelta(minutes=5),
                last_updated_before=now + timedelta(minutes=5),
            )
            activities = client.activity_runs.query_by_pipeline_run(
                group, factory, run_id, window
            )
            for activity in activities.value:
                if activity.status == "Failed":
                    log(
                        "failed_activity",
                        activity=activity.activity_name,
                        code=(activity.error or {}).get("errorCode"),
                        child_run_id=(activity.output or {}).get("pipelineRunId"),
                    )
            raise RuntimeError(
                f"ADF run {run_id} ended with {run.status}. Check ADF Monitor."
            )
        time.sleep(10)
    raise TimeoutError(f"Run may still be active. Resume with --run-id {run_id}")


def verified_count(container, manifest: dict) -> int:
    return sum(
        verify_file(container, manifest["batch_id"], f) for f in manifest["files"]
    )


def run_batch(client, group, factory, landing, bronze, manifest, run_id=None) -> None:
    batch = manifest["batch_id"]
    count = len(manifest["files"])
    if not run_id:
        if (
            not check_manifest(landing, manifest)
            or verified_count(landing, manifest) != count
        ):
            raise ValueError(
                "Landing is incomplete. Upload and verify this batch first."
            )
        if verified_count(bronze, manifest) == count:
            log("already_verified", batch_id=batch, files=count)
            return
        # Never automatically repeat a submission after an ambiguous network failure.
        run_id = client.pipelines.create_run(
            group, factory, MASTER, parameters={"batch_id": batch}, retry_total=0
        ).run_id
        log("submitted", run_id=run_id, batch_id=batch)
    wait_for_run(client, group, factory, run_id, batch)
    if verified_count(bronze, manifest) != count:
        raise ValueError(f"Missing Bronze file after run {run_id}")
    log(
        "bronze_verified",
        run_id=run_id,
        batch_id=batch,
        files=count,
        rows=manifest["total_rows"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["deploy", "upload", "run", "verify"])
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--ref", default="dataset")
    parser.add_argument("--run-id", help="Resume monitoring an existing run")
    args = parser.parse_args()
    if args.run_id and args.command != "run":
        parser.error("--run-id requires run")

    try:
        account = os.environ["AZURE_STORAGE_ACCOUNT"]
        with (
            DefaultAzureCredential() as credential,
            storage(account, credential) as lake,
        ):
            if args.command != "deploy":
                manifest = build_manifest(args.repo, args.ref)
                landing = lake.get_container_client("landing")
                bronze = lake.get_container_client("bronze")
                if args.command == "upload":
                    created = upload_batch(args.repo, landing, manifest)
                    log(
                        "landing_verified",
                        batch_id=manifest["batch_id"],
                        created=created,
                        files=len(manifest["files"]),
                    )
                    return
                if args.command == "verify":
                    count = verified_count(bronze, manifest)
                    if count != len(manifest["files"]):
                        raise ValueError(f"Only {count} Bronze files found")
                    log("bronze_verified", batch_id=manifest["batch_id"], files=count)
                    return
            group = os.environ["AZURE_RESOURCE_GROUP"]
            factory = os.environ["AZURE_DATA_FACTORY"]
            with DataFactoryManagementClient(
                credential, os.environ["AZURE_SUBSCRIPTION_ID"]
            ) as client:
                if args.command == "deploy":
                    deploy(client, group, factory, account)
                else:
                    run_batch(
                        client, group, factory, landing, bronze, manifest, args.run_id
                    )
    except KeyError as error:
        parser.error(f"Missing setting {error}")
    except (
        AzureError,
        OSError,
        ValueError,
        RuntimeError,
        yaml.YAMLError,
        subprocess.CalledProcessError,
    ) as error:
        parser.exit(1, f"{args.command} failed: {error}\n")


if __name__ == "__main__":
    main()
