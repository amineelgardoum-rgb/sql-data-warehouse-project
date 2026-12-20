from hashlib import sha256

import pytest
from pydantic import ValidationError

from ingestion.validation import Source, summarize
from orchestration.cdc import (
    DATASET,
    FLOW,
    check_pipeline,
    new_keys_flow,
    snapshot_dataset,
)

SALES = Source(columns=["order", "product", "price"], key=["order", "product"])
HEADER = b"order,product,price\r\n"


def test_python_keeps_raw_rows_and_leaves_cdc_to_adf():
    data = HEADER + b"A,P1,10\r\nA,P1,11\r\nA,,12\r\n"
    assert summarize(data, SALES) == {
        "rows": 3,
        "size_bytes": len(data),
        "sha256": sha256(data).hexdigest(),
        "key_columns": ["order", "product"],
    }


@pytest.mark.parametrize(
    "bad_key", [[], ["wrong"], ["order", "order"], ["order", "product", "price"]]
)
def test_invalid_keys_rejected(bad_key):
    with pytest.raises(ValidationError):
        Source(columns=SALES.columns, key=bad_key)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        HEADER,
        b"product,order,price\nP1,A,10\n",
        HEADER + b"A,P1\n",
        HEADER + b"A,P1,10,extra\n",
    ],
)
def test_invalid_csv_fails_before_upload(data):
    with pytest.raises(ValueError):
        summarize(data, SALES)


def test_adf_reads_two_bronze_snapshots_and_returns_a_count():
    csv = snapshot_dataset().serialize()["properties"]
    assert csv["typeProperties"]["location"]["fileSystem"] == "bronze"
    flow = new_keys_flow().serialize()["properties"]["typeProperties"]
    assert [s["dataset"]["referenceName"] for s in flow["sources"]] == [
        DATASET,
        DATASET,
    ]
    assert flow["sinks"] == [{"name": "Report"}]
    script = "\n".join(flow["scriptLines"])
    assert "groupBy(k1, k2)" in script
    assert "negate: true" in script
    assert "new_keys = count()" in script


def test_adf_only_compares_changed_files():
    pipeline = check_pipeline().serialize()["properties"]
    guard = pipeline["activities"][0]["typeProperties"]
    assert "previous_sha256" in guard["expression"]["value"]
    assert guard["ifFalseActivities"] == []
    flow = guard["ifTrueActivities"][0]["typeProperties"]["dataFlow"]
    assert flow["referenceName"] == FLOW
    sources = flow["datasetParameters"]
    assert "parameters.batch_id" in sources["NewFile"]["folder"]["value"]
    assert "parameters.previous_batch_id" in sources["OldFile"]["folder"]["value"]
