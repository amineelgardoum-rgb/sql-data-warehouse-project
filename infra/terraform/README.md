# Phase 1 · Azure ingestion foundation

Run the platform commands from `infra/terraform/`. The separate [bootstrap](bootstrap/)
root provisions the Azure Blob backend. Each root has its own state key.

## Ownership of ingestion

| Component | Responsibility |
| --- | --- |
| Terraform | Provision the lake, four containers, empty factory, identities and role assignments. |
| Python deployment command (later) | Create or update the factory's linked services, datasets, pipelines and schedules through the Azure SDK when definitions change. |
| Python batch command (later) | Validate the CSVs, upload to Landing, publish the manifest last, trigger the deployed master pipeline with the batch ID and monitor the run. |
| Azure Data Factory | Read the manifest and copy bytes from Landing to Bronze. |

A new batch must reuse the deployed pipeline. There is no Terraform hook that starts
Python or transfers data. The [outputs](outputs.tf) provide the storage endpoints,
container names, factory information and uploader identity. Read them after deployment
with `terraform output -json`. Supply the subscription ID through the runtime configuration.
The current uploader role covers Landing only. Grant pipeline run and monitoring
permissions separately when the orchestration runtime is introduced.

## Migration baseline

Remote heads matched the local branches during inspection on 2026-12-20.

| Branch | Commit | Treatment |
| --- | --- | --- |
| main | `05b1fbd` | Preserve SQL Server scripts, tests, diagrams, catalog and license as the reference implementation. |
| dataset | `60ff51b` | Preserve the six CSVs byte for byte. Pin the commit for a future comparison run. |
| infra | `bd2abd9` | Original infrastructure snapshot before replacing the root configuration. |

The previous local state tracked 23 managed instances at serial 34, including three
linked services, twelve datasets and one pipeline. The old configuration, untracked
ADF work, diagram, state and backups are archived locally in the Git-ignored
`terraform.legacy/` directory. The archived files use a `.disabled` suffix.
Verify them locally with `(cd terraform.legacy && sha256sum -c SHA256SUMS)`.
This archive contains sensitive data. Keep a secure copy outside the working
tree before cleaning the checkout. Never commit it or copy it into a build context.

The old Azure group `rg-dataops-platforme`, lake `staminedataops2026` and factory
`adf-amine-dataops-platforme-2026` remain separate. The old factory's account-wide
grant remains in the archived state. Nothing here removes Azure resources or
transfers ownership of the previous factory to Python.

1. Keep the original branches intact. For integration, branch from the pinned
   main commit in a separate worktree and bring across the new tracked infrastructure
   files once reviewed. Avoid merging the infra branch's removal of the SQL tree
   or copying the CSVs to a new branch.
2. Start with empty dev state in a dedicated account. Never initialize this
   platform root with legacy state. On another existing checkout, isolate any old
   local state, ADF files and cached backend settings before initializing.
3. After later phases, compare the same source snapshot in both systems. Reconcile
   raw bytes and counts, Silver business keys, order lines, quantities, revenue and
   missing dimension matches. Compare on business keys because Gold uses
   `ROW_NUMBER()` for surrogate keys. Decide on cutover and legacy retirement separately.

### Source evidence for later reconciliation

CSV records were counted with a CSV reader excluding the header. Each file had a
consistent column count. These are raw record counts before any cleansing.

| Directory | File | Records | Observed header |
| --- | --- | ---: | --- |
| source_crm | cust_info.csv | 18,494 | cst_id, cst_key, cst_firstname, cst_lastname, cst_marital_status, cst_gndr, cst_create_date |
| source_crm | prd_info.csv | 397 | prd_id, prd_key, prd_nm, prd_cost, prd_line, prd_start_dt, prd_end_dt |
| source_crm | sales_details.csv | 60,398 | sls_ord_num, sls_prd_key, sls_cust_id, sls_order_dt, sls_ship_dt, sls_due_dt, sls_sales, sls_quantity, sls_price |
| source_erp | CUST_AZ12.csv | 18,484 | CID, BDATE, GEN |
| source_erp | LOC_A101.csv | 18,484 | CID, CNTRY |
| source_erp | PX_CAT_G1V2.csv | 37 | ID, CAT, SUBCAT, MAINTENANCE |

The original Bronze loader truncates tables and uses Windows paths for bulk inserts.
It targets `erp_cut_az12` while the DDL creates `erp_cust_az12`. The DDL also has
`cst_material_status`, `dbate` and `country` where the CSV headers use
`cst_marital_status`, `BDATE` and `CNTRY`. Resolve these mappings explicitly later.
Do not execute those scripts against a live warehouse to inspect them.

Silver selects the latest customer, normalizes codes, derives product end dates,
repairs sales figures and cleans ERP identifiers and birth dates. Gold enriches
customers and active products and joins them to order lines. The reference has
two dimensions and a sales fact. A date dimension would be new.

```bash
git show 05b1fbd:scripts/silver/proc_silver_load
git show 05b1fbd:scripts/gold/ddl_gold.sql
git show 05b1fbd:tests/gold_layer_check.sql
git ls-tree -r --name-only 60ff51b datasets/
```

## What the configuration does

| Files | Responsibility |
| --- | --- |
| Both roots' versions.tf, providers.tf and lock files | Use Terraform 1.9+ within 1.x, AzureRM 4.81.x locked to 4.81.0, Entra authentication and no automatic provider registration. |
| bootstrap/main.tf, variables.tf, outputs.tf | A separate resource group, Standard LRS Blob account, private tfstate container and one operator grant. Blob versioning and 14-day soft delete protect state. |
| Both backend.tf files | Azure Blob backend with Entra authentication and native locking. Separate bootstrap and platform blob keys. |
| ./main.tf, variables.tf, environments/ | Resource group, tags, region, environment and a deterministic suffix derived from the subscription. Only dev has been planned. |
| ./storage.tf | Standard LRS StorageV2 with hierarchical namespace, seven-day soft delete and four private filesystems created via the ARM container API. |
| ./data_factory.tf, identities.tf | Factory, system-assigned identity, independent user-assigned uploader identity and three container assignments. |
| ./outputs.tf | Names, Blob and DFS endpoints, container map and resource/identity IDs. No credentials or keys. |
| Both tests/ directories | Mocked Terraform plan tests of storage protection, identity roles, container scopes and environment validation. |

| Principal | Scope | Azure role |
| --- | --- | --- |
| State operator | tfstate | Storage Blob Data Contributor |
| Future uploader | landing | Storage Blob Data Contributor |
| Factory system identity | landing | Storage Blob Data Reader |
| Factory system identity | bronze | Storage Blob Data Contributor |

Neither workload gets access to state, Silver or Gold. Contributor includes deletion
within its scope. No grant attaches the uploader identity to a laptop user. Later
local ingestion needs its own narrowly scoped grant or an Azure runtime with the
identity attached. ADF application permissions are deferred.

The dev design keeps authenticated public endpoints for the CLI and Azure integration
runtime. Storage disallows anonymous access, Shared Key and local users, and requires
HTTPS with TLS 1.2. There are no private endpoints or network allowlists. Revisit network
isolation and resilience before production. LRS keeps costs down. Stored data,
retained versions and transactions can incur charges. Review version retention as
state grows. Terraform guards the storage accounts, containers and groups with
`prevent_destroy` while those blocks remain in configuration.

See the [AzureRM backend guide](https://developer.hashicorp.com/terraform/language/backend/azurerm),
[ADF managed identity access](https://learn.microsoft.com/en-us/azure/data-factory/connector-azure-data-lake-storage#managed-identity)
and [AzureRM container API](https://registry.terraform.io/providers/hashicorp/azurerm/4.81.0/docs/resources/storage_container).

## Validate and review without deploying

Run from `infra/terraform` in Bash. Use the intended Azure subscription and check
the name before continuing. The dev region is Germany West Central, allowed by the
inspected student subscription. Microsoft.Storage, Microsoft.DataFactory,
Microsoft.ManagedIdentity and Microsoft.Authorization were registered.

```bash
umask 077
az account show --query '{name:name,state:state}' -o table
export ARM_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export TF_VAR_state_principal_id="$(az ad signed-in-user show --query id -o tsv)"
for root in bootstrap .; do
  terraform -chdir="$root" fmt -check -recursive
  terraform -chdir="$root" init -backend=false -lockfile=readonly
  terraform -chdir="$root" validate
  terraform -chdir="$root" test
done
```

The preview uses the signed-in user's Entra object ID as the initial state operator.
Keep that value stable on later runs, even when another person deploys. Changing it
replaces the assignment. Use a dedicated group if multiple operators need access.

### First-build preview only

The Blob backend cannot be initialized before its account exists. To review both
plans ahead of approval, copy only the configuration into empty temporary directories
and override the backend there. This produces speculative plans. **Never apply
from these copies or use this approach to assess drift in a deployed environment.**

```bash
(
  set -eu
  preview="$(mktemp -d)"
  for root in bootstrap .; do
    target="$preview/bootstrap"
    if [ "$root" = . ]; then target="$preview/platform"; fi
    mkdir "$target"
    cp "$root/"*.tf "$root/.terraform.lock.hcl" "$target/"
    cp bootstrap/first-run.tf.example "$target/first_run_override.tf"
    terraform -chdir="$target" init -input=false -lockfile=readonly
  done
  terraform -chdir="$preview/bootstrap" plan -input=false
  terraform -chdir="$preview/platform" plan -input=false -var-file="$PWD/environments/dev.tfvars"
)
```

Expected for a fresh dev build is **4 bootstrap additions and 11 platform additions**.
An ADF system identity is part of the factory. The independent uploader counts as
one resource. Stop on any unexpected change, deletion, old resource name or application
object. Local review copies in `plans/*.tfplan.txt` omit operator identifiers.
Do not commit plans, credentials, state, data files or the old untracked experiments.

## After explicit approval only

### 1. Create the backend once

Only on the initial deployment, after confirming no previous bootstrap state exists,
activate the temporary local backend in **bootstrap only**. Review the saved plan
again before applying it. Applying a saved plan does not prompt for confirmation.

```bash
cp -n bootstrap/first-run.tf.example bootstrap/first_run_override.tf
terraform -chdir=bootstrap init -lockfile=readonly
terraform -chdir=bootstrap plan -out=bootstrap.tfplan
terraform -chdir=bootstrap show bootstrap.tfplan
```

After bootstrap approval, run these steps individually. Wait for the role to
propagate before migration. Confirm copying only the new bootstrap state when
Terraform prompts. If the destination is already populated, stop and investigate.

```bash
terraform -chdir=bootstrap apply bootstrap.tfplan
export STATE_ACCOUNT="$(terraform -chdir=bootstrap output -raw storage_account_name)"
az storage container show --auth-mode login --account-name "$STATE_ACCOUNT" --name tfstate --query name
mv bootstrap/first_run_override.tf bootstrap/.terraform/first_run_override.tf.disabled
terraform -chdir=bootstrap init -migrate-state -backend-config="storage_account_name=$STATE_ACCOUNT"
terraform -chdir=bootstrap state list
az storage blob exists --auth-mode login --account-name "$STATE_ACCOUNT" --container-name tfstate --name bootstrap/terraform.tfstate --query exists
```

Verify four managed resources and a remote blob before proceeding. Keep any local
state backups secure. On a fresh checkout with existing state, skip first-run
setup and use `terraform -chdir=bootstrap init -backend-config="storage_account_name=$STATE_ACCOUNT"`
with the recorded account name. Never use the first-run override again.

### 2. Replan dev against Blob state

```bash
terraform init -lockfile=readonly \
  -backend-config="storage_account_name=$STATE_ACCOUNT" \
  -backend-config="key=platform/dev/terraform.tfstate"
terraform plan -var-file=environments/dev.tfvars -out=dev.tfplan
terraform show dev.tfplan
```

Review the remote-backed plan and obtain dev deployment approval before applying.
After an approved apply, the verification plan should return exit code 0.

```bash
terraform apply dev.tfplan
terraform output
terraform plan -var-file=environments/dev.tfvars -detailed-exitcode
az storage container-rm list -g "$(terraform output -raw resource_group_name)" \
  --storage-account "$(terraform output -raw storage_account_name)" --query '[].name'
```

Staging and production files are examples only. Use separate backend access
boundaries for production. A distinct blob key isolates state contents logically,
but a container-level role covers every key. Use a fresh working directory for
each environment and always pair its backend key with the matching variable file.
Python ingestion requires separate approval.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Missing subscription or token | Run `az login`, verify the selected subscription and re-export the two environment variables. |
| Backend initialization requested during preview | Use the isolated copies above. `init -backend=false` supports validation only. |
| Backend 403 | Confirm the operator object ID and container-level data role. Wait for RBAC propagation and retry with Entra login. Keep the local state intact during recovery. |
| Role assignment denied | Check `Microsoft.Authorization/roleAssignments/write` for the deployer. A resource contributor alone cannot grant roles. |
| Name taken or policy denial | Check storage and ADF name availability and allowed locations before the first apply. Changing names after deployment may force replacement. |
| Unexpected deletions or ADF application objects | Stop. Check the root directory, state key, subscription and environment. Never migrate the archived state into either backend key. |
| State lock error | Check for another active operation and wait for it to finish. Investigate stale locks before intervention. |
