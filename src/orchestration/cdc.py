"""Build ADF definitions for review. No Azure credentials or network calls."""

import json
from pathlib import Path

from azure.mgmt.datafactory import models as adf

DATASET = "DS_BRONZE_SNAPSHOT_CSV"
FLOW = "DF_COUNT_NEW_KEYS"


def expression(value: str) -> dict:
    return {"type": "Expression", "value": value}


def snapshot_dataset() -> adf.DatasetResource:
    csv = adf.DelimitedTextDataset(
        linked_service_name=adf.LinkedServiceReference(
            type="LinkedServiceReference", reference_name="LS_ADLS_GEN2"
        ),
        parameters={
            "folder": adf.ParameterSpecification(type="String"),
            "filename": adf.ParameterSpecification(type="String"),
        },
        location=adf.AzureBlobFSLocation(
            file_system="bronze",
            folder_path=expression("@dataset().folder"),
            file_name=expression("@dataset().filename"),
        ),
        first_row_as_header=True,
        column_delimiter=",",
        quote_char='"',
        escape_char='"',
    )
    return adf.DatasetResource(properties=csv)


def new_keys_flow() -> adf.DataFlowResource:
    script = Path(__file__).with_name("new_keys.dfs").read_text(encoding="utf-8")
    dataset = adf.DatasetReference(type="DatasetReference", reference_name=DATASET)
    steps = [
        "NewColumns",
        "OldColumns",
        "ValidNew",
        "ValidOld",
        "UniqueNew",
        "OnlyNew",
        "Totals",
    ]
    flow = adf.MappingDataFlow(
        sources=[
            adf.DataFlowSource(name="NewFile", dataset=dataset),
            adf.DataFlowSource(name="OldFile", dataset=dataset),
        ],
        transformations=[adf.Transformation(name=step) for step in steps],
        sinks=[adf.DataFlowSink(name="Report")],
        script_lines=script.splitlines(),
    )
    return adf.DataFlowResource(properties=flow)


def snapshot_path(batch_parameter: str) -> dict:
    return {
        "folder": expression(
            f"@concat('batches/', pipeline().parameters.{batch_parameter}, '/', "
            "first(split(pipeline().parameters.file.path, '/')))"
        ),
        "filename": expression("@last(split(pipeline().parameters.file.path, '/'))"),
    }


def check_pipeline() -> adf.PipelineResource:
    # For a single-column key, first and last select the same column.
    flow = adf.DataFlowReference(
        type="DataFlowReference",
        reference_name=FLOW,
        parameters={
            "keyOne": expression("'@{first(pipeline().parameters.file.key_columns)}'"),
            "keyTwo": expression("'@{last(pipeline().parameters.file.key_columns)}'"),
        },
        dataset_parameters={
            "NewFile": snapshot_path("batch_id"),
            "OldFile": snapshot_path("previous_batch_id"),
        },
    )
    check = adf.IfConditionActivity(
        name="FileChanged",
        expression=adf.Expression(
            type="Expression",
            value="@not(equals(pipeline().parameters.file.sha256, pipeline().parameters.previous_sha256))",
        ),
        if_true_activities=[
            adf.ExecuteDataFlowActivity(name="CountNewKeys", data_flow=flow)
        ],
        if_false_activities=[],
    )
    return adf.PipelineResource(
        parameters={
            "batch_id": adf.ParameterSpecification(type="String"),
            "previous_batch_id": adf.ParameterSpecification(type="String"),
            "file": adf.ParameterSpecification(type="Object"),
            "previous_sha256": adf.ParameterSpecification(type="String"),
        },
        activities=[check],
    )


if __name__ == "__main__":
    definitions = {
        DATASET: snapshot_dataset().serialize(),
        FLOW: new_keys_flow().serialize(),
        "PL_CHECK_NEW_KEYS": check_pipeline().serialize(),
    }
    print(json.dumps(definitions, indent=2))
