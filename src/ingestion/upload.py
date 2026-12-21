"""Publish one validated snapshot to ADLS Gen2. The manifest is the ready marker."""

import json
import re
from hashlib import sha256
from pathlib import Path

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient, ContainerClient, ContentSettings

from ingestion.ingest import git


def storage(account: str, credential) -> BlobServiceClient:
    if not re.fullmatch("[a-z0-9]{3,24}", account):
        raise ValueError("Expected an Azure storage account name")
    return BlobServiceClient(
        f"https://{account}.blob.core.windows.net", credential=credential, retry_total=3
    )


def read_blob(container: ContainerClient, path: str) -> bytes | None:
    try:
        return container.download_blob(path).readall()
    except ResourceNotFoundError as error:
        if error.error_code != "BlobNotFound":
            raise
        return None


def create_once(container: ContainerClient, path: str, data: bytes, mime: str) -> bool:
    try:
        container.upload_blob(
            path,
            data,
            overwrite=False,
            content_settings=ContentSettings(content_type=mime),
        )
        return True
    except ResourceExistsError:
        # The caller verifies the stored bytes, including concurrent uploads.
        return False


def check_manifest(container: ContainerClient, manifest: dict) -> bool:
    path = f"batches/{manifest['batch_id']}/manifest.json"
    raw = read_blob(container, path)
    if raw is None:
        return False
    saved = json.loads(raw)
    # Identical files can also occur in a later Git commit.
    if any(saved.get(k) != manifest[k] for k in ("batch_id", "files", "total_rows")):
        raise ValueError(f"Conflicting manifest at {path}")
    return True


def verify_file(container: ContainerClient, batch: str, file: dict) -> bool:
    path = f"batches/{batch}/{file['path']}"
    raw = read_blob(container, path)
    if raw is None:
        return False
    if len(raw) != file["size_bytes"] or sha256(raw).hexdigest() != file["sha256"]:
        raise ValueError(f"Content mismatch in {container.container_name}/{path}")
    return True


def upload_batch(repo: Path, landing: ContainerClient, manifest: dict) -> int:
    batch = manifest["batch_id"]
    ready = check_manifest(landing, manifest)
    created = 0
    for file in manifest["files"]:
        name = file["path"]
        if not ready:
            data = git(
                repo, "cat-file", "blob", f"{manifest['source_commit']}:datasets/{name}"
            )
            if sha256(data).hexdigest() != file["sha256"]:
                raise ValueError(f"Source changed for {name}")
            created += create_once(landing, f"batches/{batch}/{name}", data, "text/csv")
        if not verify_file(landing, batch, file):
            raise ValueError(f"Missing Landing file {name}")

    if not ready:
        create_once(
            landing,
            f"batches/{batch}/manifest.json",
            json.dumps(manifest, indent=2).encode(),
            "application/json",
        )
        if not check_manifest(landing, manifest):
            raise ValueError("Landing manifest was not published")
    return created
