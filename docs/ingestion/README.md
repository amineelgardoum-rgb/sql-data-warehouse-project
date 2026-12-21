# CSV ingestion from Git to Azure Bronze

[Open the interactive diagram](stack.html) · [Light PNG](stack.png) · [Dark PNG](stack-dark.png) · [Azure test and cleanup](../../TRANSFER.md)

![Local Python validates and uploads six CSV files to Landing. A separate run starts Data Factory, which copies the files to Bronze. Python checks Bronze against Git.](stack.png)

**Start with one question. Where are the bytes right now?** The dry run reads Git. Upload publishes a complete batch in Landing. Run tells Azure Data Factory (ADF) to copy the files to Bronze. Verification reads Bronze back. Python runs on the local machine today. ADF executes the copy in Azure.

This describes the working tree on `ingestion`. The local snapshot tests exercise simulated storage. The last development access check denied the local user access to list blobs in both containers. The live copy remains unverified.

## 1. Follow one file

Trace `source_crm/cust_info.csv` through the reference commit `60ff51b26886a094ce1cf7750c051c1461fdecaa`. Below, `B` stands for the full 64-character batch ID.

| Stage | Input or output | What happens |
| --- | --- | --- |
| Git | `datasets/source_crm/cust_info.csv` | Python reads the blob at the selected commit without checking out the dataset branch. |
| Validation | `source_crm/cust_info.csv` | The configured header matches. Python counts 18,494 rows, measures 855,395 bytes and records SHA-256 beginning `5e00eca4`. |
| Landing | `landing/batches/B/source_crm/cust_info.csv` | The uploader creates the blob if missing and checks the stored bytes. |
| Ready marker | `landing/batches/B/manifest.json` | The uploader writes one manifest after checking **all six** files. It includes the relative CSV path and checksum. |
| Master pipeline | `batch_id=B` | Lookup reads the manifest. The loop passes this entry's relative path and the batch ID to a child run. |
| Child pipeline | `folder=batches/B/source_crm`, `filename=cust_info.csv` | Two binary datasets use the same parameters and different containers. |
| Bronze | `bronze/batches/B/source_crm/cust_info.csv` | Python downloads this copy. Both byte length and SHA-256 must match the Git file. |

The manifest stays in Landing. A complete reference batch has **seven Landing blobs and six Bronze CSVs**. The old `main` branch procedure `scripts/bronze/proc_load_bronze.sql` truncates and reloads tables. The Azure implementation keeps separate snapshot directories. It never executes the SQL scripts or writes Silver or Gold.

## 2. Start from the command

[transfer.py](../../src/orchestration/transfer.py) is the entry point for Azure operations. [ingest.py](../../src/ingestion/ingest.py) is also executable by itself. A shell invocation runs one command and exits. There is no background watcher.

| Command | Function calls in order | Observable result |
| --- | --- | --- |
| `ingestion.ingest` | `build_manifest` → `resolve_snapshot` → `git` and `summarize` per file | Prints JSON to stdout. No Azure client is required. |
| `transfer deploy` | `main` → `deploy` → `definitions` → SDK `create_or_update` | Six `deployed` events. No batch starts. |
| `transfer upload` | `main` → `build_manifest` → `upload_batch` → `check_manifest`, `create_once`, `verify_file` | `landing_verified` reports the number of newly created CSVs. |
| `transfer run` | `main` → `build_manifest` → `run_batch` → prechecks → `create_run` → `wait_for_run` → `verified_count` | `submitted`, `adf_run` and `bronze_verified`, or `already_verified` on a complete replay. |
| `transfer verify` | `main` → `build_manifest` → `verified_count` → `verify_file` for each expected Bronze blob | Read-only `bronze_verified` event. No ADF call or Landing check. |
| `orchestration.cdc` | `snapshot_dataset`, `new_keys_flow`, `check_pipeline` → SDK serialization | Prints three proposed objects locally. No deployment or comparison runs. |

`upload`, `run` and `verify` rebuild the manifest from Git. Keep the same revision and source configuration for the entire batch. There is no need to pass the JSON printed by the dry run to another command.

## 3. How the files interact

Read the modules in this order. The directory names below are relative to the repository root.

| File | Who uses it | What it supplies |
| --- | --- | --- |
| [pyproject.toml](../../pyproject.toml) and [uv.lock](../../uv.lock) | `uv sync --locked` | Python 3.11+, the Azure SDKs, Pydantic, PyYAML, pytest and Ruff with locked versions. |
| [config/sources.yml](../../config/sources.yml) | `ingest.CONFIG` and `transfer.deploy` | Exact relative paths, ordered columns and one or two candidate key columns. Deployment takes the length of this mapping for ADF's expected count. |
| [src/ingestion/validation.py](../../src/ingestion/validation.py) | `ingest.build_manifest` | `Source` validates the YAML fields. `summarize` reads strict UTF-8 CSV with optional BOM, checks the header, field counts and at least one data row, then returns file statistics. |
| [src/ingestion/ingest.py](../../src/ingestion/ingest.py) | CLI, `transfer.py`, `upload.py` | Resolves the Git revision, checks the exact CSV inventory, hashes original bytes and builds a dictionary. Exposes `git()` so the uploader can reread that same revision. |
| [src/ingestion/upload.py](../../src/ingestion/upload.py) | `transfer.main`, `run_batch` and `verified_count` | Builds the Blob client, checks the saved manifest, writes missing blobs, reads them back and validates sizes and hashes. It exposes helpers used for **both** containers. |
| [src/orchestration/definitions.py](../../src/orchestration/definitions.py) | `transfer.deploy` | Builds Azure SDK objects and ADF expressions. The iterator yields each object with its SDK collection and name. Importing it publishes nothing. |
| [src/orchestration/transfer.py](../../src/orchestration/transfer.py) | Operator CLI | Selects credentials and clients, dispatches one operation, logs JSON events and exits with an error on failures. This is the only module that submits factory definitions or runs. |
| [src/orchestration/cdc.py](../../src/orchestration/cdc.py) | Separate preview CLI | Builds a proposed CSV dataset, a Mapping Data Flow and a conditional pipeline. It reads the sibling script below. |
| [src/orchestration/new_keys.dfs](../../src/orchestration/new_keys.dfs) | `cdc.new_keys_flow` | Data Flow script for comparing business keys across two Bronze snapshots. The transfer command never loads it. |

### The manifest contract

The reference snapshot yields the following inventory. Keys describe the intended grain for future comparisons. The raw transfer retains duplicates and empty values.

| Relative path | Data rows | Bytes | Configured key |
| --- | ---: | ---: | --- |
| `source_crm/cust_info.csv` | 18,494 | 855,395 | `cst_id` |
| `source_crm/prd_info.csv` | 397 | 26,934 | `prd_id` |
| `source_crm/sales_details.csv` | 60,398 | 3,588,116 | `sls_ord_num`, `sls_prd_key` |
| `source_erp/CUST_AZ12.csv` | 18,484 | 561,549 | `CID` |
| `source_erp/LOC_A101.csv` | 18,484 | 402,669 | `CID` |
| `source_erp/PX_CAT_G1V2.csv` | 37 | 1,169 | `ID` |
| **Total** | **116,294** | **5,435,832** | |

- `source_commit` identifies the Git revision. The reader uses local Git objects, so uncommitted CSV edits and unfetched remote commits are invisible.
- `files[]` contains `path`, `rows`, `size_bytes`, `sha256` and `key_columns` for each source. `total_rows` adds the six data row counts, excluding headers.
- `batch_id` is SHA-256 of Python's JSON encoding of the sorted list of path and checksum pairs. The reference value is `5927215f0b1a71b007b84e267a48757267f58dc91ff59bfc2a7118a44d79084f`.
- A new commit with identical bytes and paths reuses the batch. A single byte change yields a new directory for the **entire** snapshot. A key-only configuration change can keep the ID but conflict with a saved manifest because the file entries include the keys. Investigate the configuration before retrying.

## 4. What Azure Data Factory executes

### Deploy separately

Python publishes these six objects in dependency order. Redeploy when the definitions, target account or inventory contract change. Routine file updates use the existing objects.

| Object | Depends on | Purpose |
| --- | --- | --- |
| `LS_ADLS_GEN2` | Factory system identity and the account DFS endpoint | Connects all three datasets to the same storage account. |
| `DS_LANDING_BINARY` | Linked service, `folder`, `filename` | Reads one raw file from Landing. |
| `DS_BRONZE_BINARY` | Linked service, `folder`, `filename` | Writes the matching path in Bronze. |
| `DS_BATCH_MANIFEST` | Linked service and `folder` | Reads the fixed JSON filename `manifest.json` in Landing. |
| `PL_INGEST_FILE` | Both binary datasets | Accepts `batch_id` and `path` and executes `CopyBinary`. |
| `PL_INGEST_MASTER` | Manifest dataset and child pipeline | Accepts `batch_id` and coordinates all copies. |

### Run one batch

1. Python compares the saved manifest with the local batch ID, file entries and total row count. It verifies every Landing blob and checks for existing Bronze files. A complete match ends here with `already_verified`.
2. For an incomplete, nonconflicting Bronze batch, Python submits the master once and logs the Azure run ID. Master concurrency is one. Two simultaneous callers can still queue two runs.
3. `ReadManifest` looks up `batches/B/manifest.json`. `CheckManifest` compares the supplied batch ID and deployed file count with the JSON. A mismatch executes `RejectBatch` with `InvalidManifest`. A manual trigger in ADF bypasses Python's stronger checks.
4. `CopyAllFiles` loops over `firstRow.files`. Up to three `CopyFile` activities invoke children concurrently and wait for completion. Each receives the master batch ID and `@item().path`.
5. `CopyBinary` copies one file with consistency validation, hierarchy preservation, a ten-minute activity timeout and two retries 30 seconds apart. The expressions use the first and last path components. The contract assumes exactly `source_folder/filename.csv`. Adding deeper paths requires changing the expressions.
6. Python polls the master every ten seconds for up to 30 minutes. On success it downloads every expected Bronze file and compares length and SHA-256 with Git. The final row count comes from the source manifest. This checks the listed files, without scanning for extra blobs or recounting rows in Azure.

## 5. Infrastructure and identities

The Python process receives names and subscription settings through environment variables. It never reads Terraform state. The Blob SDK targets `blob.core.windows.net` while ADF uses `dfs.core.windows.net`. Both endpoints address the same hierarchical namespace.

| Files under infra/terraform | Responsibility |
| --- | --- |
| [bootstrap/main.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/bootstrap/main.tf) and [backend.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/backend.tf) | Separate remote state storage and Azure AD authentication for the backend. The dev state key is `platform/dev/terraform.tfstate`. State is independent of the batch manifest. |
| [versions.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/versions.tf), [providers.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/providers.tf), [variables.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/variables.tf), [environments/dev.tfvars](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/environments/dev.tfvars) | Terraform and provider constraints, subscription selection, environment and location. |
| [main.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/main.tf) and [storage.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/storage.tf) | Resource group, ADLS Gen2 account with Shared Key disabled, private Landing, Bronze, Silver and Gold containers. |
| [data_factory.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/data_factory.tf) and [identities.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/identities.tf) | Factory, system identity, separate uploader identity and container-scoped role assignments. |
| [dev_test_access.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/dev_test_access.tf) | Optional temporary dev operator grants. No user receives access by default. |
| [outputs.tf](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/outputs.tf) | Resource names and endpoints for configuration. See the mapping below. |

| Principal | Landing | Bronze | Job |
| --- | --- | --- | --- |
| Local Python operator via `DefaultAzureCredential` | Storage Blob Data Contributor | Storage Blob Data Reader | Upload and verify. Publishing, starting and monitoring ADF also require factory permissions. |
| ADF system-assigned identity | Storage Blob Data Reader | Storage Blob Data Contributor | Read the manifest and CSVs, write the binary copies. |
| User-assigned uploader identity | Storage Blob Data Contributor | No role here | Reserved for a future job. These grants alone cannot run the entire CLI. |

Azure CLI sign-in can supply the local identity. An environment credential may take precedence. A role assigned to the factory does not grant the operator access. Check the principal and container scope before changing permissions.

## 6. Run and verify

### Local exercise

Start anywhere in the checkout and keep the same Bash session. Pin the local dataset branch once. For the exact reference result, set `REF` to the full commit in section 1.

```bash
cd "$(git rev-parse --show-toplevel)"
export REPO="$PWD"
export PYTHONPATH=src
export REF="$(git rev-parse --verify 'dataset^{commit}')"
uv sync --locked
uv run --locked python -m ingestion.ingest --ref "$REF"
SNAPSHOT_REPO="$REPO" uv run --locked pytest -q
```

The reference integration test pins its own commit. It can pass even when your selected `REF` differs. Inspect the dry-run JSON to confirm your chosen source.

### Approved development run

Use the initialized development backend and confirm the Azure CLI subscription. These output commands only read the existing state. Stop if an output fails or the resource names point to the wrong environment.

```bash
az account show --query '{name:name,state:state}' -o table
export AZURE_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export ARM_SUBSCRIPTION_ID="$AZURE_SUBSCRIPTION_ID"
tf="${INFRA_REPO:?Set INFRA_REPO to the absolute path of your infra checkout}/infra/terraform"
export AZURE_STORAGE_ACCOUNT="$(terraform -chdir="$tf" output -raw storage_account_name)"
export AZURE_RESOURCE_GROUP="$(terraform -chdir="$tf" output -raw resource_group_name)"
export AZURE_DATA_FACTORY="$(terraform -chdir="$tf" output -raw data_factory_name)"
```

Resolve access first. The [transfer runbook](../../TRANSFER.md) covers the temporary role plan and revocation. After approval, run each command separately and stop on errors. Azure activity and storage may incur charges.

```bash
# Once per definition change
uv run --locked python -m orchestration.transfer deploy

# For each approved snapshot
uv run --locked python -m orchestration.transfer upload --ref "$REF"
uv run --locked python -m orchestration.transfer run --ref "$REF"

# Optional independent read-back
uv run --locked python -m orchestration.transfer verify --ref "$REF"
```

For a new batch, resolve the updated local Git revision, inspect the new dry run and repeat upload and run. A matching completed replay reports `created=0` and `already_verified`. Remove any temporary dev grants after testing, including after failure.

## 7. Recovery and tests

| Symptom | What to do |
| --- | --- |
| Invalid inventory, header or row width | Compare the reported source path and line with the YAML and selected commit. Validation stops before upload. |
| 403 on a blob | Check which identity is running the command and its data role. Only a `BlobNotFound` error counts as an absent file. |
| Upload interrupted before the manifest | Repeat upload with the same revision. Existing files are checked and missing CSVs are created. |
| Published file missing or bytes differ | Stop and investigate the named path. The uploader will not repair a published batch or overwrite a conflicting file. A partial matching Bronze batch may recopy existing files. |
| `failed_activity` | In ADF Studio → Monitor → Pipeline runs, find the master ID, failed activity and child ID when supplied. Check the factory identity for copy failures. |
| Timeout or lost submission response | The Azure run may still be active. Find the existing **master run ID** in Monitor before attempting a fresh submission. |

Resume polling with the same Git revision. The CLI validates the pipeline name and batch ID, then checks Bronze on completion.

```bash
read -r -p "Existing master run ID? " RUN_ID
uv run --locked python -m orchestration.transfer run --ref "$REF" --run-id "$RUN_ID"
```

| Test file | Evidence |
| --- | --- |
| [tests/conftest.py](../../tests/conftest.py) | In-memory Landing and Bronze clients with create-only behavior and missing blob errors. |
| [tests/unit/test_ingest.py](../../tests/unit/test_ingest.py) | Invalid CSVs and key configuration, raw-row preservation and serialized CDC definitions. |
| [tests/unit/test_transfer.py](../../tests/unit/test_transfer.py) | Manifest ordering, recovery, conflicting bytes, SDK definitions, skip behavior, failed activities and post-copy integrity. |
| [tests/integration/test_snapshot.py](../../tests/integration/test_snapshot.py) | Uses six real Git blobs, repeats upload, simulates the Bronze copy and deliberately corrupts one byte. Requires `SNAPSHOT_REPO`. |

The local tests do not validate Azure permissions or execute ADF expressions. The implementation reads whole files into memory and logs to stdout. There is no scheduled job or durable application audit table in this feature.

## 8. Where change detection fits

**Current behavior** — Editing one price changes the file digest and batch ID. All six files enter a new snapshot. Replaying unchanged files avoids a second completed copy.

**Preview** — Run `uv run --locked python -m orchestration.cdc` locally to inspect the proposed `DS_BRONZE_SNAPSHOT_CSV`, `DF_COUNT_NEW_KEYS` and `PL_CHECK_NEW_KEYS`. The proposed pipeline compares current and previous file hashes. For a changed file the data flow reads both Bronze snapshots, trims keys, filters blanks, deduplicates the new keys and counts those absent from the old snapshot.

A new customer ID can increase this count. A changed name for an existing ID cannot. A missing key is not reported as a deletion. Repeated products on one sales order may need a distinct line identifier. The transfer has no previous-batch selector and does not deploy or invoke this preview.
