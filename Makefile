# Run from the repository root. The default target never contacts Azure.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.ONESHELL:
.NOTPARALLEL:
.DEFAULT_GOAL := help

REPO ?= $(CURDIR)
REF ?= dataset
ENV ?= dev
export REPO REF RUN_ID ENV

ifneq ($(words $(ENV)),1)
$(error Choose ENV=dev, ENV=staging or ENV=prod)
endif
ifneq ($(ENV),$(filter dev staging prod,$(ENV)))
$(error Choose ENV=dev, ENV=staging or ENV=prod)
endif
export PYTHONPATH := src

UV := uv run --locked
MANIFEST := $(UV) python -m ingestion.ingest --repo "$$REPO" --ref "$$REF"
TRANSFER := $(UV) python -m orchestration.transfer

.PHONY: help setup dry-run preview test integration lint check
.PHONY: show-env deploy upload run verify ingest resume

help:
	@printf '%s\n' \
	  'Local ingestion (no Azure credentials)' \
	  '  make setup         Sync the locked Python environment with uv' \
	  '  make dry-run       Validate the CSV snapshot and print its JSON manifest' \
	  '  make preview       Save manifest.json and adf-preview.json under artifacts/' \
	  '  make test          Run unit tests' \
	  '  make integration   Test the reference snapshot with in-memory storage' \
	  '  make lint          Check Ruff rules and formatting' \
	  '  make check         Run lint, unit and integration checks' \
	  '' \
	  'Azure: ENV=dev (default), ENV=staging or ENV=prod. See TRANSFER.md.' \
	  '  make show-env      Show the selected resource names without starting a job' \
	  '  make deploy        Publish the six ADF copy objects separately' \
	  '  make ingest        Upload, run the copy and independently verify Bronze' \
	  '  make upload        Publish and verify Landing only' \
	  '  make run           Start or skip the ADF copy and check Bronze' \
	  '  make resume        Monitor an existing master run (requires RUN_ID)' \
	  '  make verify        Read and check Bronze only' \
	  '' \
	  'Inputs: REF=dataset (local Git ref or SHA), REPO=current checkout' \
	  'Example: make dry-run REF=origin/dataset' \
	  'Example: make show-env ENV=staging' \
	  'Example: make ingest ENV=dev' \
	  'Resume:  make resume ENV=dev REF=<original-commit> RUN_ID=<master-run-id>'

setup:
	uv sync --locked

dry-run:
	@$(MANIFEST)

# Stage both outputs before replacing any previous successful preview.
preview:
	@mkdir -p artifacts
	tmp=$$(mktemp -d artifacts/.preview.XXXXXXXX)
	trap 'rm -f "$$tmp/manifest.json" "$$tmp/adf-preview.json"; rmdir "$$tmp"' EXIT
	$(MANIFEST) > "$$tmp/manifest.json"
	$(UV) python -m orchestration.cdc > "$$tmp/adf-preview.json"
	mv "$$tmp/manifest.json" "$$tmp/adf-preview.json" artifacts/
	printf 'Saved artifacts/manifest.json and artifacts/adf-preview.json\n'

test:
	$(UV) pytest -q tests/unit

integration:
	SNAPSHOT_REPO="$$REPO" $(UV) pytest -q tests/integration

lint:
	$(UV) ruff check src tests
	$(UV) ruff format --check src tests

check: lint test integration

# Match infra/terraform/{main,storage,data_factory}.tf without switching state.
# A shell that still exports dev names must never redirect a staging or prod run.
define select_env
if [[ -z "$${AZURE_SUBSCRIPTION_ID:-}" ]]; then
    AZURE_SUBSCRIPTION_ID=$$(az account show --query id -o tsv)
fi
: "$${AZURE_SUBSCRIPTION_ID:?Set AZURE_SUBSCRIPTION_ID or sign in with az login}"
export AZURE_SUBSCRIPTION_ID="$${AZURE_SUBSCRIPTION_ID,,}"
suffix=$$(printf 'dwh-%s' "$$AZURE_SUBSCRIPTION_ID" | sha256sum | cut -c1-10)
set_target() {
    if [[ -n "$${!1:-}" && "$${!1}" != "$$2" ]]; then
        printf '%s conflicts with ENV=%s. Unset it or set it to %s.\n' "$$1" "$$ENV" "$$2" >&2
        exit 2
    fi
    export "$$1=$$2"
}
set_target AZURE_STORAGE_ACCOUNT "stdwh$${ENV}$${suffix}"
set_target AZURE_RESOURCE_GROUP "rg-dwh-$$ENV-$$suffix"
set_target AZURE_DATA_FACTORY "adf-dwh-$$ENV-$$suffix"
endef

show-env:
	@$(select_env)
	printf 'ENV=%s\nAZURE_RESOURCE_GROUP=%s\nAZURE_STORAGE_ACCOUNT=%s\nAZURE_DATA_FACTORY=%s\n' \
	    "$$ENV" "$$AZURE_RESOURCE_GROUP" "$$AZURE_STORAGE_ACCOUNT" "$$AZURE_DATA_FACTORY"

# Resolve the ref once, even if the dataset branch moves between CLI calls.
define pin_source
commit=$$(git -C "$$REPO" rev-parse --verify --end-of-options "$$REF^{commit}")
printf 'Source commit: %s\n' "$$commit" >&2
endef
SOURCE_ARGS := --repo "$$REPO" --ref "$$commit"

deploy:
	@$(select_env)
	$(TRANSFER) deploy

upload verify:
	@# Storage-only callers may have a lake name without a subscription or Azure CLI.
	if [[ -n "$${AZURE_STORAGE_ACCOUNT:-}" && -z "$${AZURE_SUBSCRIPTION_ID:-}" ]]; then
	    if [[ ! "$$AZURE_STORAGE_ACCOUNT" =~ ^stdwh$${ENV}[0-9a-f]{10}$$ ]]; then
	        echo "AZURE_STORAGE_ACCOUNT conflicts with ENV=$$ENV" >&2
	        exit 2
	    fi
	else
	    $(select_env)
	fi
	$(pin_source)
	$(TRANSFER) $@ $(SOURCE_ARGS)

# Never silently submit a fresh run when the operator supplied a run ID.
define check_new_run
if [[ -n "$${RUN_ID:-}" ]]; then
    echo 'Use make resume with RUN_ID. Unset RUN_ID for a new batch.' >&2
    exit 2
fi
$(select_env)
$(pin_source)
endef

run:
	@$(check_new_run)
	$(TRANSFER) run $(SOURCE_ARGS)

ingest:
	@$(check_new_run)
	$(TRANSFER) upload $(SOURCE_ARGS)
	$(TRANSFER) run $(SOURCE_ARGS)
	$(TRANSFER) verify $(SOURCE_ARGS)

resume:
	@: "$${RUN_ID:?Set RUN_ID to the existing master run ID}"
	$(select_env)
	$(pin_source)
	$(TRANSFER) run $(SOURCE_ARGS) --run-id "$$RUN_ID"
