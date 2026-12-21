"""ADF resources for manifest-driven binary copies. No deployment on import."""

from azure.mgmt.datafactory import models as adf

LINK = "LS_ADLS_GEN2"
LANDING = "DS_LANDING_BINARY"
BRONZE = "DS_BRONZE_BINARY"
MANIFEST = "DS_BATCH_MANIFEST"
CHILD = "PL_INGEST_FILE"
MASTER = "PL_INGEST_MASTER"


def expr(value: str) -> adf.Expression:
    return adf.Expression(type="Expression", value=value)


def strings(*names: str) -> dict:
    return {name: adf.ParameterSpecification(type="String") for name in names}


def dataset(container: str, *, manifest: bool = False) -> adf.DatasetResource:
    kind = adf.JsonDataset if manifest else adf.BinaryDataset
    location = adf.AzureBlobFSLocation(
        file_system=container,
        folder_path=expr("@dataset().folder"),
        file_name="manifest.json" if manifest else expr("@dataset().filename"),
    )
    return adf.DatasetResource(
        properties=kind(
            linked_service_name=adf.LinkedServiceReference(
                type="LinkedServiceReference", reference_name=LINK
            ),
            location=location,
            parameters=strings("folder") if manifest else strings("folder", "filename"),
        )
    )


def file_reference(name: str) -> adf.DatasetReference:
    return adf.DatasetReference(
        type="DatasetReference",
        reference_name=name,
        parameters={
            "folder": expr(
                "@concat('batches/',pipeline().parameters.batch_id,'/',first(split(pipeline().parameters.path,'/')))"
            ),
            "filename": expr("@last(split(pipeline().parameters.path,'/'))"),
        },
    )


def file_pipeline() -> adf.PipelineResource:
    copy = adf.CopyActivity(
        name="CopyBinary",
        inputs=[file_reference(LANDING)],
        outputs=[file_reference(BRONZE)],
        source=adf.BinarySource(
            store_settings=adf.AzureBlobFSReadSettings(recursive=False)
        ),
        sink=adf.BinarySink(
            store_settings=adf.AzureBlobFSWriteSettings(
                copy_behavior="PreserveHierarchy"
            )
        ),
        validate_data_consistency=True,
        policy=adf.ActivityPolicy(
            timeout="0.00:10:00", retry=2, retry_interval_in_seconds=30
        ),
    )
    return adf.PipelineResource(
        parameters=strings("batch_id", "path"), activities=[copy]
    )


def master_pipeline(expected_count: int) -> adf.PipelineResource:
    lookup = adf.LookupActivity(
        name="ReadManifest",
        first_row_only=True,
        dataset=adf.DatasetReference(
            type="DatasetReference",
            reference_name=MANIFEST,
            parameters={
                "folder": expr("@concat('batches/',pipeline().parameters.batch_id)")
            },
        ),
        source=adf.JsonSource(
            store_settings=adf.AzureBlobFSReadSettings(recursive=False)
        ),
    )
    row = "activity('ReadManifest').output.firstRow"
    validate = adf.IfConditionActivity(
        name="CheckManifest",
        depends_on=[
            adf.ActivityDependency(
                activity=lookup.name, dependency_conditions=["Succeeded"]
            )
        ],
        expression=expr(
            f"@and(equals({row}.batch_id,pipeline().parameters.batch_id),equals(length({row}.files),{expected_count}))"
        ),
        if_true_activities=[],
        if_false_activities=[
            adf.FailActivity(
                name="RejectBatch",
                error_code="InvalidManifest",
                message="Wrong batch ID or file count",
            )
        ],
    )
    child = adf.ExecutePipelineActivity(
        name="CopyFile",
        wait_on_completion=True,
        pipeline=adf.PipelineReference(type="PipelineReference", reference_name=CHILD),
        parameters={
            "batch_id": expr("@pipeline().parameters.batch_id"),
            "path": expr("@item().path"),
        },
    )
    loop = adf.ForEachActivity(
        name="CopyAllFiles",
        is_sequential=False,
        batch_count=3,
        depends_on=[
            adf.ActivityDependency(
                activity=validate.name, dependency_conditions=["Succeeded"]
            )
        ],
        items=expr(f"@{row}.files"),
        activities=[child],
    )
    return adf.PipelineResource(
        parameters=strings("batch_id"),
        concurrency=1,
        activities=[lookup, validate, loop],
    )


def definitions(account: str, expected_count: int):
    # Without a key or service principal, ADF authenticates with its system identity.
    service = adf.AzureBlobFSLinkedService(
        url=f"https://{account}.dfs.core.windows.net"
    )
    yield "linked_services", LINK, adf.LinkedServiceResource(properties=service)
    yield "datasets", LANDING, dataset("landing")
    yield "datasets", BRONZE, dataset("bronze")
    yield "datasets", MANIFEST, dataset("landing", manifest=True)
    yield "pipelines", CHILD, file_pipeline()
    yield "pipelines", MASTER, master_pipeline(expected_count)
