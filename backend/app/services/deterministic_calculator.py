"""Deterministic CSV peak calculation core.

This module intentionally has no HTTP/FastAPI dependency.  It accepts the
frozen rule/dataset dictionaries and returns JSON-serialisable dictionaries.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
import os
from pathlib import Path
from typing import Any, Mapping


CALCULATOR_VERSION = "paperprobe-calc-0.1"


class CalculationFailure(ValueError):
    """A contract-level validation failure represented by an error envelope."""

    def __init__(self, code: str, message: str, *, details: Mapping[str, Any] | None = None,
                 blocking: bool = True, retryable: bool = True,
                 task_id: str | None = None, rule_id: str | None = None,
                 dataset_id: str | None = None, fields: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})
        self.blocking = blocking
        self.retryable = retryable
        self.task_id = task_id
        self.rule_id = rule_id
        self.dataset_id = dataset_id
        self.fields = list(fields or [])

    def as_dict(self) -> dict[str, Any]:
        return {"error": {
            "code": self.code,
            "message": self.message,
            "details": self.details,
            "blocking": self.blocking,
            "retryable": self.retryable,
            "task_id": self.task_id,
            "rule_id": self.rule_id,
            "dataset_id": self.dataset_id,
            "fields": self.fields,
        }}


def error_response(code: str, message: str, **kwargs: Any) -> dict[str, Any]:
    """Build an error.schema.json compatible response without raising."""
    return CalculationFailure(code, message, **kwargs).as_dict()


def _number(value: Any, field: str, *, allow_none: bool = False) -> float | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool):
        raise ValueError(field)
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(field) from None
    if not math.isfinite(result):
        raise ValueError(field)
    return result


def _variable(rule: Mapping[str, Any], symbol: str) -> Mapping[str, Any] | None:
    for var in rule.get("variables") or []:
        if isinstance(var, Mapping) and var.get("symbol") == symbol:
            return var
    return None


def _axes(rule: Mapping[str, Any]) -> tuple[Mapping[str, Any] | None, Mapping[str, Any] | None]:
    variables = [var for var in (rule.get("variables") or []) if isinstance(var, Mapping)]
    x_var = _variable(rule, "x") or (variables[0] if variables else None)
    y_var = _variable(rule, "y") or (variables[1] if len(variables) > 1 else None)
    return x_var, y_var


def _read_csv(dataset: Mapping[str, Any]) -> tuple[list[str], list[dict[str, str]], bytes]:
    """Read supported dataset representations and preserve original bytes."""
    media_type = dataset.get("media_type")
    source_kind = dataset.get("source_kind")
    filename = str(dataset.get("filename") or "")
    if media_type and media_type != "text/csv":
        raise CalculationFailure("unsupported_file_format", "首版只支持 CSV 文件", details={"media_type": media_type},
                                 dataset_id=dataset.get("dataset_id"), fields=["dataset.media_type"])
    if source_kind and source_kind != "csv":
        raise CalculationFailure("unsupported_file_format", "首版只支持 CSV 文件", details={"source_kind": source_kind},
                                 dataset_id=dataset.get("dataset_id"), fields=["dataset.source_kind"])
    if filename and not filename.lower().endswith(".csv"):
        raise CalculationFailure("unsupported_file_format", "首版只支持 CSV 文件", details={"filename": filename},
                                 dataset_id=dataset.get("dataset_id"), fields=["dataset.filename"])

    raw: bytes
    source = dataset.get("content_csv", dataset.get("csv_text", dataset.get("content")))
    path_value = dataset.get("file_path", dataset.get("path"))
    if source is None and path_value is not None:
        path = Path(os.fspath(path_value))
        if not path.is_file():
            raise CalculationFailure("file_not_found", "CSV 数据文件不存在", details={"path": str(path)},
                                     dataset_id=dataset.get("dataset_id"), fields=["dataset.file_path"])
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise CalculationFailure("file_not_found", f"无法读取 CSV 数据文件: {exc}",
                                     dataset_id=dataset.get("dataset_id"), fields=["dataset.file_path"])
        if not filename:
            filename = path.name
    elif source is not None:
        raw = source if isinstance(source, bytes) else str(source).encode("utf-8-sig")
    else:
        raise CalculationFailure("file_not_found", "未提供 CSV 数据文件", dataset_id=dataset.get("dataset_id"),
                                 fields=["dataset.file_path", "dataset.content_csv"])

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CalculationFailure("malformed_csv", "CSV 文件不是有效的 UTF-8 文本", details={"reason": str(exc)},
                                     dataset_id=dataset.get("dataset_id"), fields=["dataset.file_path"])
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = list(reader.fieldnames or [])
        if not headers or any(not h for h in headers) or len(set(headers)) != len(headers):
            raise ValueError("missing or duplicate header")
        rows = []
        for row in reader:
            if None in row:  # extra fields are malformed for deterministic use
                raise ValueError("row has more fields than header")
            if any(value is None for value in row.values()):
                raise ValueError("row has fewer fields than header")
            rows.append({str(k): str(v) for k, v in row.items()})
    except (csv.Error, ValueError) as exc:
        raise CalculationFailure("malformed_csv", f"CSV 结构无法解析: {exc}",
                                 dataset_id=dataset.get("dataset_id"), fields=["dataset.content_csv"])
    return headers, rows, raw


def _error_item(code: str, message: str, *, details: Mapping[str, Any] | None = None,
                blocking: bool = True, retryable: bool = True, task_id: str | None = None,
                rule_id: str | None = None, dataset_id: str | None = None,
                fields: list[str] | None = None) -> dict[str, Any]:
    return CalculationFailure(code, message, details=details, blocking=blocking, retryable=retryable,
                              task_id=task_id, rule_id=rule_id, dataset_id=dataset_id,
                              fields=fields).as_dict()["error"]


class DeterministicCalculator:
    """Pure Python implementation of the initial CSV + ``peak`` operation."""

    calculator_version = CALCULATOR_VERSION

    def calculate(self, *, rule: Mapping[str, Any], dataset: Mapping[str, Any],
                  x_min: Any, x_max: Any, task_id: str | None = None,
                  reported_value: Any = None, paper_record_value: Any = None,
                  result_id: str | None = None, range_unit: str | None = None) -> dict[str, Any]:
        # Gate before touching the data file, so an unconfirmed rule cannot run.
        rule_id = rule.get("rule_id")
        dataset_id = dataset.get("dataset_id")
        context = {"task_id": task_id, "rule_id": rule_id, "dataset_id": dataset_id}
        if rule.get("status") != "confirmed" or rule.get("user_confirmed") is not True:
            raise CalculationFailure("rule_not_confirmed", "规则尚未由用户确认，不能运行核验",
                                     details=context, retryable=True, **context,
                                     fields=["rule.status", "rule.user_confirmed"])
        if rule.get("operation") != "peak":
            raise CalculationFailure("unsupported_operation", "首版只支持 operation=peak",
                                     details={"operation": rule.get("operation")}, retryable=False,
                                     **context, fields=["rule.operation"])

        variables = [var for var in (rule.get("variables") or []) if isinstance(var, Mapping)]
        x_var, y_var = _axes(rule)
        x_symbol = str((x_var or {}).get("symbol") or "x")
        y_symbol = str((y_var or {}).get("symbol") or "y")
        required_fields = []
        if not rule.get("formula"): required_fields.append("rule.formula")
        if not x_var: required_fields.append(f"rule.variables[{x_symbol}]")
        if not y_var: required_fields.append(f"rule.variables[{y_symbol}]")
        if x_var and (not x_var.get("unit") or not x_var.get("source_column")):
            required_fields.extend(["rule.variables[x].unit", "rule.variables[x].source_column"])
        if y_var and (not y_var.get("unit") or not y_var.get("source_column")):
            required_fields.extend(["rule.variables[y].unit", "rule.variables[y].source_column"])
        if not rule.get("paper_source"): required_fields.append("rule.paper_source")
        if not isinstance(rule.get("tolerance"), Mapping): required_fields.append("rule.tolerance")
        if required_fields:
            raise CalculationFailure("rule_needs_context", "规则缺少执行所需的公式、变量、单位、映射或出处",
                                     details=context, **context, fields=required_fields)

        try:
            lo, hi = _number(x_min, "x_min"), _number(x_max, "x_max")
        except ValueError:
            raise CalculationFailure("invalid_range", "区间边界必须是有限数值", details={"x_min": x_min, "x_max": x_max},
                                     **context, fields=["range.x_min", "range.x_max"])
        assert lo is not None and hi is not None
        if lo > hi:
            raise CalculationFailure("invalid_range", "区间下界不能大于上界", details={"x_min": lo, "x_max": hi},
                                     **context, fields=["range.x_min", "range.x_max"])
        range_unit = range_unit or rule.get("range_unit") or rule.get("x_unit") or x_var.get("unit")
        if not range_unit:
            raise CalculationFailure("unit_missing", "区间缺少 x 单位", **context, fields=["range.unit"])
        if x_var.get("unit") and range_unit != x_var.get("unit"):
            raise CalculationFailure("unit_mismatch", "区间单位与规则 x 单位不一致",
                                     details={"range_unit": range_unit, "rule_unit": x_var.get("unit")},
                                     **context, fields=["range.unit", "rule.variables[x].unit"])

        headers, rows, raw = _read_csv(dataset)
        x_col, y_col = str(x_var.get("source_column")), str(y_var.get("source_column"))
        missing = [c for c in (x_col, y_col) if c not in headers]
        if missing:
            error = _error_item("missing_column", f"缺少目标列 {', '.join(missing)}",
                                details={"columns": missing}, **context,
                                fields=[f"dataset.columns.{c}" for c in missing])
            return self._result_failure(
                rule, dataset, lo, hi, range_unit, task_id, result_id,
                paper_record_value,
                {"non_numeric_rows": [], "nan_rows": [], "inf_rows": [],
                 "out_of_range_invalid_values_ignored": 0},
                [error],
            )
        # Declared units, when supplied, are checked against the confirmed rule.
        declared = {str(c.get("name")): c for c in (dataset.get("columns") or []) if isinstance(c, Mapping)}
        for col, var in ((x_col, x_var), (y_col, y_var)):
            unit = declared.get(col, {}).get("declared_unit")
            if unit is not None and unit != var.get("unit"):
                raise CalculationFailure("unit_mismatch", f"列 {col} 的单位与规则不一致",
                                         details={"column": col, "data_unit": unit, "rule_unit": var.get("unit")},
                                         **context, fields=[f"dataset.columns[{col}].declared_unit"])

        non_numeric_rows: list[int] = []
        nan_rows: list[int] = []
        inf_rows: list[int] = []
        ignored = 0
        selected: list[tuple[int, float, float]] = []
        # Report physical CSV line numbers: header is line 1, first data row is line 2.
        for row_no, row in enumerate(rows, 2):
            try:
                x = _number(row.get(x_col), x_col)
            except ValueError:
                # An invalid x cannot be established as in-range; record it as ignored.
                ignored += 1
                continue
            in_range = lo <= x <= hi
            try:
                y_raw = row.get(y_col)
                if isinstance(y_raw, str) and not y_raw.strip():
                    raise ValueError
                y = _number(y_raw, y_col)
            except ValueError:
                if in_range:
                    non_numeric_rows.append(row_no)
                else:
                    ignored += 1
                continue
            if y is None or not math.isfinite(y):
                # _number normally rejects these, retained for defensive clarity.
                if in_range:
                    (nan_rows if math.isnan(y) else inf_rows).append(row_no)
                else:
                    ignored += 1
                continue
            if in_range:
                selected.append((row_no, x, y))

        # Distinguish NaN/Inf from generic text by inspecting selected raw values.
        for row_no in range(2, len(rows) + 2):
            if row_no in non_numeric_rows:
                raw_value = rows[row_no - 2].get(y_col, "")
                try:
                    f = float(str(raw_value).strip())
                    if math.isnan(f):
                        non_numeric_rows.remove(row_no); nan_rows.append(row_no)
                    elif math.isinf(f):
                        non_numeric_rows.remove(row_no); inf_rows.append(row_no)
                except (TypeError, ValueError):
                    pass
        quality = {"non_numeric_rows": non_numeric_rows, "nan_rows": nan_rows,
                   "inf_rows": inf_rows, "out_of_range_invalid_values_ignored": ignored}
        errors: list[dict[str, Any]] = []
        if non_numeric_rows:
            errors.append(_error_item("non_numeric_value", "选区内目标列含无法转换的值",
                                      details={"rows": non_numeric_rows}, **context, fields=[y_col]))
        if nan_rows:
            errors.append(_error_item("no_finite_values", "选区内目标列含 NaN 值",
                                      details={"rows": nan_rows}, **context, fields=[y_col]))
        if inf_rows:
            errors.append(_error_item("no_finite_values", "选区内目标列含 Inf 值",
                                      details={"rows": inf_rows}, **context, fields=[y_col]))
        if errors:
            return self._result_failure(rule, dataset, lo, hi, range_unit, task_id, result_id,
                                        paper_record_value, quality, errors)
        if not selected:
            errors.append(_error_item("empty_range", "筛选区间内没有数据点", details={"x_min": lo, "x_max": hi},
                                      **context, fields=["range.x_min", "range.x_max"]))
            return self._result_failure(rule, dataset, lo, hi, range_unit, task_id, result_id,
                                        paper_record_value, quality, errors)

        peak_row, peak_x, peak_y = max(selected, key=lambda item: item[2])
        reported = None
        if reported_value is not None:
            try:
                reported = _number(reported_value, "reported_value")
            except ValueError:
                raise CalculationFailure("reported_value_invalid", "论文报告值必须是有限数值", **context,
                                         fields=["reported_value"])
        result_id = result_id or self._result_id(task_id, rule_id, dataset_id, lo, hi)
        rows_used = [r[0] for r in selected]
        result = self._base_result(rule, dataset, result_id, task_id, lo, hi, range_unit,
                                   peak_x, peak_y, reported, paper_record_value, rows_used,
                                   quality, errors=[], peak_csv_row=peak_row)
        if reported is None:
            return result
        absolute = abs(peak_y - reported)
        relative_undefined = reported == 0
        relative_pct = None if relative_undefined else absolute / abs(reported) * 100
        tolerance = dict(rule.get("tolerance") or {})
        difference = {"absolute": absolute, "relative_pct": relative_pct,
                      "relative_difference_undefined": relative_undefined, "tolerance": tolerance}
        result["difference"] = difference
        if relative_undefined:
            result["comparison_status"] = "undefined"
            if tolerance.get("type") == "absolute":
                passed = absolute <= float(tolerance.get("value", -1))
                result["comparison_status"] = "passed" if passed else "different"
                result["status"] = "passed" if passed else "different"
            else:
                result["status"] = "not_evaluable"
                result["errors"].append(_error_item("relative_difference_undefined", "报告值为 0，无法定义相对差异",
                                                     details={"reported_value": 0}, blocking=False, retryable=True,
                                                     **context, fields=["reported_value", "tolerance.type"]))
            return result
        if tolerance.get("type") == "absolute":
            passed = absolute <= float(tolerance.get("value", -1))
        elif tolerance.get("type") == "relative":
            passed = relative_pct <= float(tolerance.get("value", -1))
        else:
            raise CalculationFailure("invalid_rule", "容差类型必须为 relative 或 absolute", **context,
                                     fields=["rule.tolerance.type"])
        result["comparison_status"] = "passed" if passed else "different"
        result["status"] = "passed" if passed else "different"
        return result

    def _result_id(self, task_id: Any, rule_id: Any, dataset_id: Any, lo: float, hi: float) -> str:
        digest = hashlib.sha256(f"{task_id}|{rule_id}|{dataset_id}|{lo}|{hi}".encode()).hexdigest()[:20]
        return f"result_{digest}"

    def _base_result(self, rule: Mapping[str, Any], dataset: Mapping[str, Any], result_id: str,
                     task_id: str | None, lo: float, hi: float, range_unit: str,
                     peak_x: float | None, peak_y: float | None, reported: float | None,
                     paper_record_value: Any, rows_used: list[int], quality: Mapping[str, Any],
                     errors: list[dict[str, Any]], status: str = "computed",
                     peak_csv_row: int | None = None) -> dict[str, Any]:
        filename = str(dataset.get("filename") or "data.csv")
        sha = str(dataset.get("sha256") or hashlib.sha256(b"").hexdigest())
        source = None
        if rows_used:
            source = {"dataset_id": dataset.get("dataset_id"), "file": filename, "sha256": sha,
                      "x_column": _axes(rule)[0].get("source_column"),
                      "y_column": _axes(rule)[1].get("source_column"), "rows": rows_used,
                      "row_range": [min(rows_used), max(rows_used)], "point_count": len(rows_used),
                      "row_number_basis": "one_based_csv_line_including_header"}
        x_var, y_var = _axes(rule)
        x_symbol = str((x_var or {}).get("symbol") or "x")
        y_symbol = str((y_var or {}).get("symbol") or "y")
        try:
            paper_record = _number(paper_record_value, "paper_record_value", allow_none=True)
        except ValueError:
            paper_record = None
        result_value = None
        if peak_x is not None:
            result_value = {"peak_x": peak_x, "peak_y": peak_y, "unit": (y_var or {}).get("unit") or "unknown"}
            if x_symbol == "dt":
                result_value["peak_dt"] = peak_x
            if peak_csv_row is not None:
                result_value["peak_csv_row"] = peak_csv_row
        return {"result_id": result_id, "task_id": task_id or str(rule.get("task_id") or "task_unknown"),
                "rule_id": rule.get("rule_id"), "dataset_id": dataset.get("dataset_id"),
                "status": status, "operation": "peak",
                "range": {"column": (x_var or {}).get("source_column") or x_symbol, "x_min": lo,
                          "x_max": hi, "unit": range_unit, "boundary": "closed"},
                "result": result_value,
                "reported_value": reported, "paper_record_value": paper_record,
                "comparison_status": "uncompared", "difference": None, "source": source,
                "calculation": {"formula": str(rule.get("formula") or f"peak = max({y_symbol})"),
                                "steps": [f"读取 {x_symbol} 和 {y_symbol} 列",
                                          f"筛选 {lo} <= {x_symbol} <= {hi}", f"取 {y_symbol} 最大值"]},
                "rule_source": rule.get("paper_source"), "errors": list(errors), "value_quality": dict(quality)}

    def _result_failure(self, rule: Mapping[str, Any], dataset: Mapping[str, Any], lo: float, hi: float,
                        range_unit: str, task_id: str | None, result_id: str | None,
                        paper_record_value: Any, quality: Mapping[str, Any], errors: list[dict[str, Any]]) -> dict[str, Any]:
        result = self._base_result(rule, dataset, result_id or self._result_id(task_id, rule.get("rule_id"), dataset.get("dataset_id"), lo, hi),
                                   task_id, lo, hi, range_unit, None, None, None, paper_record_value, [], quality, errors,
                                   status="not_evaluable")
        result["calculation"]["formula"] = str(rule.get("formula") or "peak = max(y)")
        return result

    def run(self, **kwargs: Any) -> dict[str, Any]:
        """Safe wrapper: return an error envelope for contract validation failures."""
        try:
            return self.calculate(**kwargs)
        except CalculationFailure as exc:
            return exc.as_dict()


# Functional entry points are convenient for callers that do not need a class.
def calculate_peak(**kwargs: Any) -> dict[str, Any]:
    return DeterministicCalculator().run(**kwargs)


def run_deterministic_calculation(**kwargs: Any) -> dict[str, Any]:
    return DeterministicCalculator().run(**kwargs)
