"""Check the raw file before upload. Azure Data Factory compares business keys."""

import csv
import io
from hashlib import sha256

from pydantic import BaseModel, Field, model_validator


class Source(BaseModel, extra="forbid"):
    columns: list[str] = Field(min_length=1)
    key: list[str] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def check_schema(self):
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("Column names must be unique")
        if len(set(self.key)) != len(self.key) or not set(self.key) <= set(
            self.columns
        ):
            raise ValueError("Key columns must be distinct and present in the header")
        return self


def summarize(data: bytes, source: Source) -> dict:
    with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline="") as file:
        rows = csv.reader(file, strict=True)
        if next(rows, None) != source.columns:
            raise ValueError("Unexpected CSV header or column order")

        count = 0
        for row in rows:
            if len(row) != len(source.columns):
                raise ValueError(f"Wrong field count at line {rows.line_num}")
            count += 1

    if not count:
        raise ValueError("CSV has no data rows")

    return {
        "sha256": sha256(data).hexdigest(),
        "size_bytes": len(data),
        "rows": count,
        "key_columns": source.key,
    }
