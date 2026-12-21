# GitHub Actions for warehouse ingestion

Two workflows keep application delivery separate from daily data movement. Both target the existing development lake and Data Factory. Neither provisions infrastructure, changes permissions or targets staging or production.

| Event | Checks | Azure operations |
| --- | --- | --- |
| Application pull request into `ingestion` or push to `feature/ingestion/**` affecting the application paths | Ruff, unit tests and an in-memory integration test against the fixed `60ff51b` snapshot | None |
| Application push to `ingestion` affecting those paths, or manual application run on `ingestion` | Same tests | On success, `make deploy ENV=dev` publishes the six ADF copy objects |
| CSV pull request into `dataset` | Validate the proposed snapshot with `make dry-run` | None |
| CSV push to `dataset` or a manual data run on `dataset` | Validate the event commit, record its batch ID and row count | On success, `make ingest ENV=dev` uploads, starts or skips ADF, then verifies Bronze |

## Branch layout

- `ingestion` owns Python, ADF definitions, the Makefile, tests and `ingestion-ci-cd.yml`.
- `dataset` owns the source CSVs and `ingest-dev.yml`. A workflow-only commit does not start a data copy.
- `main` holds the SQL warehouse and two small entries for [manual dispatch](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow). Select the owning branch in **Run workflow**. The entries on `main` have no Azure access.
- `infra` owns Terraform. Its state and plans stay outside Git.
- The data job checks out the application in `app/` and the event SHA in `snapshot/`. It runs the Makefile only from `app/`. The data reader opens the pinned snapshot's Git objects. The two branches never need to be merged into one another.

By default the data workflow uses the application SHA of the most recent successful `push` run of `ingestion-ci-cd.yml` on `ingestion`. If no release is available it fails before Azure login. An optional `INGESTION_CODE_SHA` variable overrides this lookup with a reviewed, full 40-character SHA, for example after a manual deployment. Remove the override to resume automatic release selection. Latest successful release lookup depends on retained GitHub Actions history.

## One-time prerequisites

Protect `main`, `ingestion` and `dataset`, particularly edits under `.github/workflows/`. A branch-based OIDC subject trusts workflows running on that branch. Require review by trusted maintainers before merging changes. Do not use privileged pull request triggers.

Use two existing Azure identities with GitHub OIDC federation. These are prerequisites managed separately by the Azure administrator. Use issuer `https://token.actions.githubusercontent.com` and audience `api://AzureADTokenExchange`. The subjects below match this repository's current default, non-immutable subject format. Recheck them on a repository rename, transfer or OIDC settings change.

| Identity | GitHub subject | Required access |
| --- | --- | --- |
| ADF publisher | `repo:amineelgardoum-rgb/sql-data-warehouse-project:ref:refs/heads/ingestion` | Create or update the linked service, datasets and pipelines only in the dev factory |
| Ingestion runner | `repo:amineelgardoum-rgb/sql-data-warehouse-project:ref:refs/heads/dataset` | Blob Data Contributor on Landing, Blob Data Reader on Bronze, start ADF pipelines, read runs and query failed activities in the dev factory |

The factory's own identity reads Landing and writes Bronze. The local developer's Azure login does not grant GitHub access. For the runner, the ADF operations are `Microsoft.DataFactory/factories/pipelines/createrun/action`, `Microsoft.DataFactory/factories/pipelineruns/read` and `Microsoft.DataFactory/factories/pipelineruns/queryactivityruns/action`.

Set these **repository variables** under **Settings → Secrets and variables → Actions → Variables**. No account key, SAS, client secret or personal access token is needed.

| Variable | Value |
| --- | --- |
| `DEV_AZURE_SUBSCRIPTION_ID` | Existing dev subscription ID |
| `DEV_AZURE_TENANT_ID` | Microsoft Entra tenant ID |
| `DEV_ADF_PUBLISHER_CLIENT_ID` | Application or managed identity **client ID** of the publisher |
| `DEV_AZURE_CLIENT_ID` | Application or managed identity **client ID** of the ingestion runner |

## Activate and verify

1. Register the two manual workflow entries on the default branch `main`. Configure the publisher subject for `ingestion` and the runner subject for `dataset` before publishing either workflow.
2. Publish the application on `ingestion`. Check that tests and `deploy-dev` succeed. Confirm six `deployed` events in the log. The deployment publishes the factory objects without starting a copy.
3. Publish the dataset workflow on `dataset`. Preserve the CSVs. For future changes, start each pull request from its owning branch and target the same branch.
4. In **Actions → Validate CSVs and ingest dev Bronze → Run workflow**, choose **dataset**. An unchanged verified snapshot should report `already_verified` and pass the final independent verification. A new or incomplete batch can incur Azure execution and storage costs.
5. For the next real CSV update, open a PR targeting `dataset`. Inspect the validation summary. Merging the CSV change automatically starts the dev ingestion job. Leave synthetic changes on their test branch unless intentionally promoting them.

A data run targets one snapshot per push. The summary shows the application commit, data commit, batch ID, source rows and ADF master run ID when submitted. Repeated identical batches share a concurrency group, and a running copy is never cancelled by a newer push. ADF also limits concurrent master runs to one.

## Recovery

- **Validation failure** — Compare the inventory, header order and field counts with `config/sources.yml` on the selected application commit. Fix the CSV or update the application contract and redeploy before retrying.
- **OIDC login failure** — Check the exact subject, tenant, client ID and subscription for the failing branch. A 403 after login requires checking the relevant storage or ADF permission.
- **Timeout** — ADF can continue after the Actions job stops. Inspect the master run in ADF Monitor before another submission. With the same application and data commits available locally, use `make resume ENV=dev REF=<dataset-sha> RUN_ID=<adf-master-id>`. The Actions run number is a different identifier.
- **Content mismatch** — Preserve the published batch. Compare Git bytes, the Landing manifest and the Bronze file before any repair. Never overwrite conflicting blobs as a retry strategy.

## References

See [GitHub workflow triggers](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows), [workflow run lookup](https://docs.github.com/en/rest/actions/workflow-runs), [GitHub OIDC subjects](https://docs.github.com/en/actions/reference/security/oidc), [Azure OIDC sign-in](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect) and [ADF resource operations](https://learn.microsoft.com/en-us/azure/role-based-access-control/permissions/analytics).
