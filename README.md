# Azure data warehouse · Python ingestion and change detection

This branch prepares CRM and ERP files for a warehouse on Azure. Python reads
one Git snapshot and produces a **batch manifest**, a JSON inventory of the
files and their checksums. A second command uses the Azure SDK to generate
Azure Data Factory (ADF) definitions for counting new business keys in Bronze.

**Start with the local preview below.** It prints JSON without an Azure login.
For uploading, publishing the binary copy pipelines, monitoring a run and
checking Bronze, see the [ADF and ADLS Gen2 test guide](TRANSFER.md).
These cloud commands are separate and require Azure permissions. The CDC
Mapping Data Flow remains a preview and is excluded from the copy test.

## Run ingestion with Make

From the repository root, use GNU Make, Bash, Git, Python 3.11+ and uv.
Run `make` to list targets. Start ingestion changes from `ingestion` and target
that branch in pull requests. The [Actions guide](docs/ingestion-actions.md)
covers delivery. The [walkthrough](docs/ingestion/README.md) traces one batch.
Terraform lives on `infra` and the SQL warehouse lives on `main`.

```bash
make setup
make dry-run              # Validate the dataset branch and print the manifest
make preview              # Save artifacts/manifest.json and artifacts/adf-preview.json
make check                # Ruff, unit tests and the in-memory integration test
```

Set `REF` to a local Git revision and `REPO` to a different dataset checkout
when needed, for example `make dry-run REF=origin/dataset`. The integration
test always uses the reference commit below. Use `make test` for unit tests alone.

### Choose an Azure environment

Use `ENV=dev` (default), `ENV=staging` or `ENV=prod` on any Azure target.
Start by checking the resource names. These commands only resolve names.
Staging and production need their own infrastructure before ingestion can run.

```bash
make show-env ENV=dev
make show-env ENV=staging
make show-env ENV=prod
```

Make derives the lake, resource group and factory names from the Terraform naming
rules using `AZURE_SUBSCRIPTION_ID` or the active Azure CLI subscription. If the
environments use different subscriptions, supply the appropriate ID with each
command. Conflicting exported resource names stop the operation. To switch away
from manually configured names, run
`unset AZURE_STORAGE_ACCOUNT AZURE_RESOURCE_GROUP AZURE_DATA_FACTORY`.
For standalone `upload` and `verify` with just a storage account, Make checks
the environment in the lake name without requiring the Azure CLI.

Review [Azure permissions and costs](TRANSFER.md#azure-prerequisites) first.
Use `make deploy ENV=dev` for initial ADF publication or after a definition,
account or file-count change. For an existing deployment, pin the snapshot
and review it before starting the transfer.

```bash
export REF="$(git rev-parse --verify 'dataset^{commit}')"
make dry-run
make ingest ENV=dev
```

`make ingest` runs `upload`, `run` and `verify` in order with one commit,
stopping on the first failure. It leaves Terraform and factory definitions alone.
After validating a batch, use `make ingest ENV=staging` and then
`make ingest ENV=prod` with the same `REF` when those environments are ready.
Each invocation targets one environment. To resume monitoring, use
`make resume ENV=dev REF=<original-commit> RUN_ID=<master-run-id>` with the
original environment, commit and master run ID.

## Run it in five minutes

Use Git, Python 3.11 or newer and [uv](https://docs.astral.sh/uv/). Start in
the repository root on `ingestion`. The CSVs live on the
separate `dataset` branch. You can read them without switching branches.

```bash
cd "$(git rev-parse --show-toplevel)"
uv sync --locked
export PYTHONPATH=src
git rev-parse --verify 'dataset^{commit}'
uv run --locked python -m ingestion.ingest --ref dataset
uv run --locked python -m orchestration.cdc
```

If the local `dataset` branch is missing, use `--ref origin/dataset` when that
remote-tracking branch exists. To retrieve it explicitly, run
`git fetch origin dataset` and use `--ref FETCH_HEAD` immediately afterwards.
The program reads local Git objects and never fetches on its own.

To save both outputs in the ignored `artifacts/` directory and reproduce the
reference run, use the exact source commit below. Run the commands in the
same shell as the setup above.

```bash
mkdir -p artifacts
uv run --locked python -m ingestion.ingest \
  --ref 60ff51b26886a094ce1cf7750c051c1461fdecaa > artifacts/manifest.json
uv run --locked python -m orchestration.cdc > artifacts/adf-preview.json
uv run --locked python -c 'import json; m=json.load(open("artifacts/manifest.json")); print(len(m["files"]), m["total_rows"], m["batch_id"])'
```

Expected output for this commit only:

```text
6 116294 5927215f0b1a71b007b84e267a48757267f58dc91ff59bfc2a7118a44d79084f
```

The ADF preview contains three named SDK definitions. It is a review file.
The transfer deployment command publishes only the binary copy workflow.

## Understand the Python code

1. [config/sources.yml](config/sources.yml) lists each relative path, the
   expected column names in order and one or two business-key columns.
2. [ingest.py](src/ingestion/ingest.py) resolves the branch to a single commit
   before discovering CSVs under `datasets/`. Reading every file from that
   commit keeps a batch consistent even if the branch moves during a run.
   Use `--repo /path/to/checkout` to read a different local repository.
3. [validation.py](src/ingestion/validation.py) validates the configuration
   with Pydantic, checks the CSV header and field count, counts data rows
   and calculates SHA-256 over the original bytes. Empty files and malformed
   records stop the batch. Business issues such as missing customer IDs stay
   in the raw files for reconciliation and later Silver processing.
4. The manifest records `source_commit`, `total_rows`, `batch_id` and a
   `files` array. Each file entry has `path`, `size_bytes`, `sha256`, `rows`
   and `key_columns`. It contains no customer row values.

The batch ID hashes the sorted pairs of file paths and SHA-256 checksums.
A replay of identical files produces the same ID, even at a different Git
commit. A one-byte change produces a different checksum. The uploader verifies existing data at this ID and publishes a ready manifest last.

### Reference snapshot

| CSV under datasets/ | Rows | Business key |
| --- | ---: | --- |
| source_crm/cust_info.csv | 18,494 | cst_id |
| source_crm/prd_info.csv | 397 | prd_id |
| source_crm/sales_details.csv | 60,398 | sls_ord_num + sls_prd_key |
| source_erp/CUST_AZ12.csv | 18,484 | CID |
| source_erp/LOC_A101.csv | 18,484 | CID |
| source_erp/PX_CAT_G1V2.csv | 37 | ID |

There are 60,398 sales lines across 27,659 orders. Order number alone would
collapse different products on one order. The chosen pair is unique in this
snapshot. If the same product can occur on two lines of one order, use a
stable source line ID before relying on this count.

## How Azure Data Factory will check the next batch

The inputs are full CSV snapshots. Here, change data capture (CDC) means
**counting distinct keys present now and absent from the last successful
snapshot**. A file checksum can identify a changed file, but it cannot tell
whether a sale was added or a price was corrected.

```mermaid
flowchart TD
    A[Current and previous file checksums] --> B{Same checksum?}
    B -->|Yes| C[Skip the data flow]
    B -->|No| D[Read both Bronze CSV snapshots]
    D --> E[Trim keys and filter missing values]
    E --> F[Group current rows by business key]
    F --> G[Keep keys absent from the previous snapshot]
    G --> H[Return a single new_keys count]
```

[cdc.py](src/orchestration/cdc.py) builds the following definitions using
`azure-mgmt-datafactory`. The comparison itself runs in ADF.

| ADF object | Responsibility |
| --- | --- |
| `DS_BRONZE_SNAPSHOT_CSV` | Read a CSV from a parameterized folder and filename in Bronze using `LS_ADLS_GEN2`. |
| `PL_CHECK_NEW_KEYS` | Compare the current file digest with the prior digest. Start the data flow only when they differ. |
| `DF_COUNT_NEW_KEYS` | Read the two snapshots, compare keys and expose the aggregate count through the `Report` cache sink. |

In [new_keys.dfs](src/orchestration/new_keys.dfs), `exists` with
`negate: true` works like SQL `NOT EXISTS`. For a single-column key, both
key parameters refer to that column. Missing keys are excluded from the
comparison. Repeated new keys count once. Neither source file is rewritten.

| Example for the next upload | Expected outcome |
| --- | --- |
| Exact replay | Data flow skipped. The caller must record zero. |
| Same order and product, new price | File changed, zero new keys. Keep the correction for downstream processing. |
| Existing order gains a different product | One new key. |
| Same previously unseen key appears twice | One new key. |
| An old key disappears | No new key. This check does not report deletes. |

A returning key counts as new if it was absent in the previous snapshot.
The flow returns a count, not a list of changed rows or a database change log.

### Contract for future CDC integration

1. Python uploads the original files to Landing and publishes the manifest last.
   ADF copies each file as binary to `bronze/batches/<batch_id>/<path>` and
   verifies the complete batch. The CSV dataset above is for comparison only.
2. The first completed snapshot establishes the baseline. Skip the comparison
   on that first run. On later runs, fail if the previous completed manifest
   or its files cannot be found. A partial upload must never become the baseline.
3. For each current manifest entry, match the previous entry by path and pass
   the four required parameters below. Paths currently have two parts, for
   example `source_crm/sales_details.csv`.
4. Collect the count or skipped result for each file. Update the last-success
   marker only after every required check succeeds. A failed run must leave
   the old marker available for a retry.

| Parameter | Value supplied by the caller |
| --- | --- |
| `batch_id` | Current manifest's batch ID |
| `previous_batch_id` | Last successfully processed batch ID |
| `file` | Current file object, including path, checksum and key columns |
| `previous_sha256` | Checksum for that path in the previous manifest |

The CDC caller and baseline persistence are pending. The binary transfer
uses a separate deployment command. Terraform owns the infrastructure.
See the [Terraform setup and runbook](https://github.com/amineelgardoum-rgb/sql-data-warehouse-project/blob/infra/infra/terraform/README.md) for identities,
container access, state management and the original SQL migration baseline.

## Test and troubleshoot

```bash
uv run --locked pytest -q
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
```

[The tests](tests/unit/test_ingest.py) cover CSV validation, raw byte checksums,
key configuration and the serialized ADF definitions. Local SDK serialization
does not compile the data flow script. Before scheduling runs, test both
branches of the checksum check in ADF with small synthetic snapshots and
verify the returned count, duplicate handling and missing-file failure.
Running or debugging a Mapping Data Flow uses billable compute.

| Symptom | What to check |
| --- | --- |
| Python cannot import ingestion or orchestration | Run from the repository root and repeat `export PYTHONPATH=src` in each new shell. |
| Git reports an unknown revision | Run `git branch -a` and select a local revision containing the CSVs. |
| Missing or unexpected CSV | Compare `git ls-tree -r --name-only dataset -- datasets/` with the YAML paths, including case. |
| Header or field count error | Inspect the reported file and line. Confirm the source contract before changing the YAML. |
| No new keys after a correction | A price or name change keeps the business key. Consult the file checksum to detect the edit. |

Further reading · [ADF change tracking](https://learn.microsoft.com/en-us/azure/data-factory/concepts-change-data-capture)
· [Exists transformation](https://learn.microsoft.com/en-us/azure/data-factory/data-flow-exists)
· [Data Factory pricing](https://azure.microsoft.com/en-us/pricing/details/data-factory/data-pipeline/)
