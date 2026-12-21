# Test the Landing to Bronze transfer

The local dry run remains available without Azure. The four commands in
[transfer.py](src/orchestration/transfer.py) use DefaultAzureCredential.
Only `deploy` changes factory definitions. Only `upload` writes Landing.
Only `run` starts ADF. The independent `verify` command reads Bronze.

## Local test, no Azure writes

Run these commands from the project checkout. The reference snapshot must
be available locally on the dataset branch or in its history.

```bash
cd "$(git rev-parse --show-toplevel)"
export REPO="$PWD"
export REF=60ff51b26886a094ce1cf7750c051c1461fdecaa
export PYTHONPATH=src
uv sync --locked
uv run --locked python -m ingestion.ingest --repo "$REPO" --ref "$REF"
SNAPSHOT_REPO="$REPO" uv run --locked pytest -q
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
```

The integration test uses the six real files in memory. It checks a repeated
upload and deliberately changes one byte of a simulated Bronze copy. It never
modifies the source snapshot. The unit tests mock Azure operations.
Live ADF expression evaluation, storage permissions and transfer success require
the cloud test below.

## Azure prerequisites

Use the development subscription and review the identity selected by
DefaultAzureCredential. A configured environment credential can take
precedence over your Azure CLI account. The local operator needs permission
to publish the six factory objects, run and monitor pipelines, upload/read
Landing and read Bronze for independent verification. The factory itself
uses its system identity to read Landing and write Bronze. These are different
identities. Keep Shared Key authentication disabled.

```bash
az account show --query '{name:name,state:state}' -o table
export AZURE_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export ARM_SUBSCRIPTION_ID="$AZURE_SUBSCRIPTION_ID"
export AZURE_STORAGE_ACCOUNT=stdwhdev1514fa328b
export AZURE_RESOURCE_GROUP=rg-dwh-dev-1514fa328b
export AZURE_DATA_FACTORY=adf-dwh-dev-1514fa328b
```

For Terraform commands, set `INFRA_REPO` to the root of a separate checkout
of the `infra` branch. To create one from a local branch, run
`git worktree add ../warehouse-infra infra` from the application root and
`export INFRA_REPO="$(cd ../warehouse-infra && pwd)"`. Follow the
[Terraform runbook](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/README.md) to initialize that checkout.

If necessary, [the optional dev role configuration](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/dev_test_access.tf)
uses two temporary container assignments. It defaults to no grants. Use it only
with explicit approval, together with the full existing Terraform root and
its initialized dev backend. Never apply an isolated copy of this file by itself.
Review the plan before applying it. Expect Storage Blob Data Contributor on
Landing and Storage Blob Data Reader on Bronze for the signed-in user.

```bash
tf="${INFRA_REPO:?Set INFRA_REPO to the absolute path of your infra checkout}/infra/terraform"
export TF_VAR_dev_test_user_object_id="$(az ad signed-in-user show --query id -o tsv)"
terraform -chdir="$tf" plan -var-file=environments/dev.tfvars -out=access.tfplan
terraform -chdir="$tf" show access.tfplan
```

Apply the reviewed plan only after permission is granted. Allow time for
RBAC propagation. No account key, connection string or SAS is required.
If the test stops early, still complete the access cleanup below.

## Cloud test after approval

ADF activity execution, storage operations and retained data can incur charges.
Keep the source revision pinned throughout the test. These commands are for
the dev account only. Run them individually and stop on errors.

```bash
uv run --locked python -m orchestration.transfer deploy
uv run --locked python -m orchestration.transfer upload --repo "$REPO" --ref "$REF"
uv run --locked python -m orchestration.transfer run --repo "$REPO" --ref "$REF"
uv run --locked python -m orchestration.transfer verify --repo "$REPO" --ref "$REF"
```

1. **Deploy once.** [definitions.py](src/orchestration/definitions.py) creates
   or updates LS_ADLS_GEN2, DS_LANDING_BINARY, DS_BRONZE_BINARY,
   DS_BATCH_MANIFEST, PL_INGEST_FILE and PL_INGEST_MASTER. It uses the
   configured file count. Redeploy after a definition or inventory change.
   This command leaves all CDC data flows, schedules and Terraform untouched.
2. **Upload.** [upload.py](src/ingestion/upload.py) validates the snapshot,
   creates missing blobs without overwriting and downloads each to check
   size and SHA-256. A ready manifest is written last at
   `landing/batches/<batch_id>/manifest.json`. Expect six CSVs plus the manifest.
   A conflicting blob fails the batch. A replay verifies the same files with
   zero new uploads. Only a missing blob is treated as absent.
3. **Run.** The CLI compares the Landing manifest and files with the pinned
   Git source. It skips a fully verified Bronze batch. Otherwise the master
   uses Lookup, checks the ID and file count, and uses ForEach to invoke
   the child in groups of up to three. Each child copies one file with binary
   consistency checks and preserves `source_crm` or `source_erp`. The master
   waits for children. The CLI logs the run ID and polls the status.
4. **Verify.** After ADF succeeds, the CLI downloads each expected Bronze file
   and checks size and SHA-256 against Git. For the reference commit expect
   six files representing 116,294 source rows. The row count comes from the
   validated manifest. The standalone verify command repeats the hash checks.

For a new batch repeat upload and run with a new pinned revision. No deployment
is needed unless the configuration or factory definitions changed. Use a single
operator per batch. A completed replay skips submission, but simultaneous
callers can still queue duplicate runs. On a partial Bronze batch the pipeline
may recopy already matching files. If any existing bytes conflict, investigate
instead of overwriting. Hash verification reads each file into memory, suitable
for these six small CSVs.

## Recovery and cleanup

- On a 403 verify the active principal, storage data role and scope. Successful
  reads of container properties alone do not prove access to blobs.
- On a failed child inspect the reported child run ID in ADF Monitor. If the
  command times out after 30 minutes, Azure may still be running. Resume with
  `run --repo "$REPO" --ref "$REF" --run-id <run-id>`. If submission lost its
  response, find the existing run in Monitor before submitting again.
- If temporary grants were applied, unset the input, review a new plan and
  revoke only the two dev_test roles after testing, including after failures.

```bash
unset TF_VAR_dev_test_user_object_id
terraform -chdir="$tf" plan -var-file=environments/dev.tfvars -out=revoke.tfplan
terraform -chdir="$tf" show revoke.tfplan
```

The grant and revoke plans use the same Terraform state. Do not apply a
cleanup plan that proposes changing resources outside the two dev_test roles.
These commands preserve the data, factory and all managed identity grants.
