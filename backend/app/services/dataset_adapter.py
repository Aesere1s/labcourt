"""Unified tabular dataset adapters for CSV and Excel (.xlsx).

Both adapters expose the same ``TabularData`` shape so the deterministic
calculator is independent from the on-disk file format.  CSV row semantics are
unchanged: data rows are numbered from 1 excluding the header and physical CSV
lines include the header as line 1.  Excel keeps its own physical coordinates:
worksheet name, header row, 1-based worksheet rows and Excel cell references.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .calculation_errors import CalculationFailure

CSV_MEDIA_TYPE = "text/csv"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SUPPORTED_SOURCE_KINDS = {"csv", "excel"}
_SOURCE_KEYS = ("content_csv", "csv_text", "content", "content_xlsx", "xlsx_bytes")


@dataclass
class TabularData:
    source_kind: str
    filename: str
    headers: list[str]
    rows: list[dict[str, str]]
    raw: bytes
    sha256: str
    header_row: int
    csv_lines: list[int] | None = None
    worksheet: str | None = None
    worksheet_rows: list[int] | None = None
    column_letters: dict[str, str] = field(default_factory=dict)

    def physical_row(self, data_row: int) -> int:
        """Return the physical location (CSV line or worksheet row) for a 1-based data row."""
        index = data_row - 1
        if self.source_kind == "excel":
            assert self.worksheet_rows is not None
            return self.worksheet_rows[index]
        assert self.csv_lines is not None
        return self.csv_lines[index]

    def cell_ref(self, column: str, worksheet_row: int) -> str:
        letter = self.column_letters.get(column)
        if not letter:
            raise ValueError(f"no column letter for {column}")
        return f"{letter}{worksheet_row}"

    def cell_range(self, x_column: str, y_column: str, worksheet_rows: list[int]) -> str:
        """Bounding box covering x/y columns across the supplied worksheet rows."""
        letters = [self.column_letters[x_column], self.column_letters[y_column]]
        letters.sort(key=_column_index)
        start = f"{letters[0]}{min(worksheet_rows)}"
        end = f"{letters[-1]}{max(worksheet_rows)}"
        return f"{start}:{end}"


def _column_index(letter: str) -> int:
    value = 0
    for char in letter:
        value = value * 26 + (ord(char.upper()) - ord("A") + 1)
    return value


def column_letter(index: int) -> str:
    """Convert a 1-based column index to its Excel column letters."""
    if index < 1:
        raise ValueError("column index must be >= 1")
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _resolve_source_kind(dataset: Mapping[str, Any]) -> str:
    source_kind = dataset.get("source_kind")
    filename = str(dataset.get("filename") or "")
    suffix = Path(filename).suffix.lower() if filename else ""
    dataset_id = dataset.get("dataset_id")
    if source_kind is None:
        if suffix == ".csv":
            source_kind = "csv"
        elif suffix == ".xlsx":
            source_kind = "excel"
        else:
            source_kind = "csv"
    if source_kind not in SUPPORTED_SOURCE_KINDS:
        raise CalculationFailure("unsupported_file_format", "仅支持 CSV 和 .xlsx 数据文件",
                                 details={"source_kind": source_kind}, dataset_id=dataset_id,
                                 fields=["dataset.source_kind"])
    if source_kind == "csv":
        if filename and not filename.lower().endswith(".csv"):
            raise CalculationFailure("unsupported_file_format", "CSV 数据集文件名必须以 .csv 结尾",
                                     details={"filename": filename}, dataset_id=dataset_id,
                                     fields=["dataset.filename"])
    elif filename and not filename.lower().endswith(".xlsx"):
        raise CalculationFailure("unsupported_file_format", "Excel 数据集仅支持 .xlsx 文件",
                                 details={"filename": filename}, dataset_id=dataset_id,
                                 fields=["dataset.filename"])
    return source_kind


def _raw_bytes(dataset: Mapping[str, Any], *, kind: str) -> tuple[bytes, str]:
    dataset_id = dataset.get("dataset_id")
    filename = str(dataset.get("filename") or "")
    raw: bytes | None = None
    for key in _SOURCE_KEYS:
        value = dataset.get(key)
        if value is None:
            continue
        raw = value if isinstance(value, bytes) else str(value).encode("utf-8-sig")
        break
    if raw is None:
        path_value = dataset.get("file_path", dataset.get("path"))
        if path_value is not None:
            path = Path(os.fspath(path_value))
            if not path.is_file():
                raise CalculationFailure("file_not_found", f"{kind.upper()} 数据文件不存在",
                                         details={"path": str(path)}, dataset_id=dataset_id,
                                         fields=["dataset.file_path"])
            try:
                raw = path.read_bytes()
            except OSError as exc:
                raise CalculationFailure("file_not_found", f"无法读取 {kind.upper()} 数据文件: {exc}",
                                         dataset_id=dataset_id, fields=["dataset.file_path"])
            if not filename:
                filename = path.name
        else:
            raise CalculationFailure("file_not_found", f"未提供 {kind.upper()} 数据文件",
                                     dataset_id=dataset_id,
                                     fields=["dataset.file_path", "dataset.content_csv"])
    return raw, filename


def _validate_media_type(dataset: Mapping[str, Any], expected: str) -> None:
    media_type = dataset.get("media_type")
    if media_type is None or media_type == expected:
        return
    raise CalculationFailure("unsupported_file_format", "数据集的 media_type 与文件格式不匹配",
                             details={"media_type": media_type, "expected": expected},
                             dataset_id=dataset.get("dataset_id"), fields=["dataset.media_type"])


def read_csv_dataset(dataset: Mapping[str, Any]) -> TabularData:
    _validate_media_type(dataset, CSV_MEDIA_TYPE)
    raw, filename = _raw_bytes(dataset, kind="csv")
    dataset_id = dataset.get("dataset_id")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CalculationFailure("malformed_csv", "CSV 文件不是有效的 UTF-8 文本",
                                     details={"reason": str(exc)}, dataset_id=dataset_id,
                                     fields=["dataset.file_path"])
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, [])
        if not headers or any(not h for h in headers) or len(set(headers)) != len(headers):
            raise ValueError("missing or duplicate header")
        rows: list[dict[str, str]] = []
        csv_lines: list[int] = []
        next_physical_line = reader.line_num + 1
        for values in reader:
            row_start_line = next_physical_line
            next_physical_line = reader.line_num + 1
            # Match DictReader's behavior of ignoring physically blank records.
            if not values:
                continue
            if len(values) > len(headers):
                raise ValueError("row has more fields than header")
            if len(values) < len(headers):
                raise ValueError("row has fewer fields than header")
            rows.append({str(key): str(value) for key, value in zip(headers, values)})
            csv_lines.append(row_start_line)
    except (csv.Error, ValueError) as exc:
        raise CalculationFailure("malformed_csv", f"CSV 结构无法解析: {exc}",
                                 dataset_id=dataset_id, fields=["dataset.content_csv"])
    return TabularData(
        source_kind="csv",
        filename=filename or "data.csv",
        headers=headers,
        rows=rows,
        raw=raw,
        sha256=hashlib.sha256(raw).hexdigest(),
        header_row=1,
        csv_lines=csv_lines,
    )


def _excel_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return str(int(value))
        return repr(value)
    if isinstance(value, int):
        return str(value)
    return str(value)


def read_excel_dataset(dataset: Mapping[str, Any]) -> TabularData:
    _validate_media_type(dataset, XLSX_MEDIA_TYPE)
    raw, filename = _raw_bytes(dataset, kind="excel")
    dataset_id = dataset.get("dataset_id")
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise CalculationFailure("calculation_failed", "缺少 openpyxl 依赖，无法读取 .xlsx 数据集",
                                 details={"dependency": "openpyxl"}, dataset_id=dataset_id,
                                 retryable=False, fields=["dataset.source_kind"])
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several archive/xml error types
        raise CalculationFailure("malformed_excel", f"Excel 文件无法解析: {type(exc).__name__}",
                                 details={"reason": str(exc)}, dataset_id=dataset_id,
                                 fields=["dataset.file_path"])
    try:
        requested_sheet = dataset.get("sheet_name")
        if requested_sheet is None:
            sheet_name = workbook.active.title if workbook.active is not None else workbook.sheetnames[0]
        else:
            sheet_name = str(requested_sheet)
            if sheet_name not in workbook.sheetnames:
                raise CalculationFailure("worksheet_not_found", f"工作表不存在: {sheet_name}",
                                         details={"worksheet": sheet_name, "available": list(workbook.sheetnames)},
                                         dataset_id=dataset_id, fields=["dataset.sheet_name"])
        worksheet = workbook[sheet_name]

        header_row_value = dataset.get("header_row", 1)
        try:
            header_row = int(header_row_value)
        except (TypeError, ValueError):
            raise CalculationFailure("header_row_invalid", "表头行号必须是正整数",
                                     details={"header_row": header_row_value}, dataset_id=dataset_id,
                                     fields=["dataset.header_row"])
        if header_row < 1:
            raise CalculationFailure("header_row_invalid", "表头行号必须是正整数",
                                     details={"header_row": header_row}, dataset_id=dataset_id,
                                     fields=["dataset.header_row"])

        materialized: list[tuple[int, list[Any]]] = []
        for row_index, row_values in enumerate(worksheet.iter_rows(values_only=True), start=1):
            materialized.append((row_index, list(row_values)))
        if header_row > len(materialized):
            raise CalculationFailure("header_row_invalid", "表头行号超出工作表范围",
                                     details={"header_row": header_row, "max_row": len(materialized)},
                                     dataset_id=dataset_id, fields=["dataset.header_row"])
        raw_header = list(materialized[header_row - 1][1])
        while raw_header and _excel_value(raw_header[-1]) == "":
            raw_header.pop()
        headers = [_excel_value(cell).strip() for cell in raw_header]
        if not headers or any(not h for h in headers):
            raise CalculationFailure("malformed_excel", "Excel 表头为空或包含空列名",
                                     details={"header_row": header_row}, dataset_id=dataset_id,
                                     fields=["dataset.header_row"])
        if len(set(headers)) != len(headers):
            raise CalculationFailure("malformed_excel", "Excel 表头包含重复列名",
                                     details={"header_row": header_row, "headers": headers},
                                     dataset_id=dataset_id, fields=["dataset.header_row"])

        rows: list[dict[str, str]] = []
        worksheet_rows: list[int] = []
        for row_index, values in materialized[header_row:]:
            values = list(values)
            while values and _excel_value(values[-1]) == "":
                values.pop()
            if not values:
                continue
            if len(values) > len(headers):
                extras = [_excel_value(cell) for cell in values[len(headers):]]
                if any(extra != "" for extra in extras):
                    raise CalculationFailure("malformed_excel", "Excel 数据行的列数多于表头",
                                             details={"worksheet_row": row_index}, dataset_id=dataset_id,
                                             fields=["dataset.content_xlsx"])
                values = values[:len(headers)]
            padded = values + [None] * (len(headers) - len(values))
            rows.append({name: _excel_value(cell) for name, cell in zip(headers, padded)})
            worksheet_rows.append(row_index)
    finally:
        workbook.close()

    letters = {name: column_letter(index + 1) for index, name in enumerate(headers)}
    return TabularData(
        source_kind="excel",
        filename=filename or "data.xlsx",
        headers=headers,
        rows=rows,
        raw=raw,
        sha256=hashlib.sha256(raw).hexdigest(),
        header_row=header_row,
        worksheet=sheet_name,
        worksheet_rows=worksheet_rows,
        column_letters=letters,
    )


class DatasetAdapter:
    """Facade choosing the CSV or Excel adapter from dataset metadata."""

    def read(self, dataset: Mapping[str, Any]) -> TabularData:
        kind = _resolve_source_kind(dataset)
        if kind == "excel":
            return read_excel_dataset(dataset)
        return read_csv_dataset(dataset)


def read_dataset(dataset: Mapping[str, Any]) -> TabularData:
    return DatasetAdapter().read(dataset)


def detect_columns(headers: list[str], rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Infer DatasetColumn metadata using the same rule for CSV and Excel."""
    columns: list[dict[str, Any]] = []
    for name in headers:
        values = [row.get(name, "") for row in rows]
        non_empty = [value for value in values if value is not None and str(value).strip() != ""]
        data_type = "unknown"
        if non_empty:
            is_number = True
            for value in non_empty:
                if isinstance(value, bool):
                    is_number = False
                    break
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    is_number = False
                    break
                if not math.isfinite(number):
                    is_number = False
                    break
            data_type = "number" if is_number else "string"
        columns.append({"name": name, "declared_unit": None, "data_type": data_type})
    return columns
