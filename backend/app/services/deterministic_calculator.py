"""Deterministic tabular peak calculation core.

This module intentionally has no HTTP/FastAPI dependency.  It accepts the
frozen rule/dataset dictionaries, reads CSV or .xlsx through ``DatasetAdapter``
and returns JSON-serialisable dictionaries.

Row-number contract (B1):
* ``rows`` / ``peak_data_row``: 1-based data record sequence, header excluded.
* CSV: ``csv_lines`` / ``peak_csv_line``: 1-based physical file line, header
  included (header is line 1, first data record is line 2).
* Excel: ``worksheet_rows`` / ``peak_worksheet_row``: 1-based worksheet row;
  ``cell_range`` / ``peak_cell``: Excel A1-style cell references.
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone
from typing import Any, Mapping

from .calculation_errors import CalculationFailure, error_item, error_response
from .dataset_adapter import DatasetAdapter, TabularData

CALCULATOR_VERSION = "paperprobe-calc-0.2"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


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


def _empty_quality() -> dict[str, Any]:
    return {
        "non_numeric_rows": [], "nan_rows": [], "inf_rows": [],
        "non_numeric_csv_lines": [], "nan_csv_lines": [], "inf_csv_lines": [],
        "non_numeric_worksheet_rows": [], "nan_worksheet_rows": [], "inf_worksheet_rows": [],
        "out_of_range_invalid_values_ignored": 0,
    }


class DeterministicCalculator:
    """Pure Python implementation of the initial ``peak`` operation."""

    calculator_version = CALCULATOR_VERSION

    def calculate(self, *, rule: Mapping[str, Any], dataset: Mapping[str, Any],
                  x_min: Any, x_max: Any, task_id: str | None = None,
                  reported_value: Any = None, paper_record_value: Any = None,
                  result_id: str | None = None, range_unit: str | None = None,
                  result_version: int = 1,
                  paper_record: Mapping[str, Any] | None = None) -> dict[str, Any]:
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

        x_var, y_var = _axes(rule)
        x_symbol = str((x_var or {}).get("symbol") or "x")
        y_symbol = str((y_var or {}).get("symbol") or "y")
        required_fields = []
        if not rule.get("formula"):
            required_fields.append("rule.formula")
        if not x_var:
            required_fields.append(f"rule.variables[{x_symbol}]")
        if not y_var:
            required_fields.append(f"rule.variables[{y_symbol}]")
        if x_var and (not x_var.get("unit") or not x_var.get("source_column")):
            required_fields.extend(["rule.variables[x].unit", "rule.variables[x].source_column"])
        if y_var and (not y_var.get("unit") or not y_var.get("source_column")):
            required_fields.extend(["rule.variables[y].unit", "rule.variables[y].source_column"])
        if not rule.get("paper_source"):
            required_fields.append("rule.paper_source")
        if not isinstance(rule.get("tolerance"), Mapping):
            required_fields.append("rule.tolerance")
        if required_fields:
            raise CalculationFailure("rule_needs_context", "规则缺少执行所需的公式、变量、单位、映射或出处",
                                     details=context, **context, fields=required_fields)

        try:
            lo, hi = _number(x_min, "x_min"), _number(x_max, "x_max")
        except ValueError:
            raise CalculationFailure("invalid_range", "区间边界必须是有限数值",
                                     details={"x_min": x_min, "x_max": x_max},
                                     **context, fields=["range.x_min", "range.x_max"])
        assert lo is not None and hi is not None
        if lo > hi:
            raise CalculationFailure("invalid_range", "区间下界不能大于上界",
                                     details={"x_min": lo, "x_max": hi},
                                     **context, fields=["range.x_min", "range.x_max"])
        range_unit = range_unit or rule.get("range_unit") or rule.get("x_unit") or x_var.get("unit")
        if not range_unit:
            raise CalculationFailure("unit_missing", "区间缺少 x 单位", **context, fields=["range.unit"])
        if x_var.get("unit") and range_unit != x_var.get("unit"):
            raise CalculationFailure("unit_mismatch", "区间单位与规则 x 单位不一致",
                                     details={"range_unit": range_unit, "rule_unit": x_var.get("unit")},
                                     **context, fields=["range.unit", "rule.variables[x].unit"])

        data: TabularData = DatasetAdapter().read(dataset)
        headers, rows = data.headers, data.rows
        x_col, y_col = str(x_var.get("source_column")), str(y_var.get("source_column"))
        missing = [c for c in (x_col, y_col) if c not in headers]
        if missing:
            error = error_item("missing_column", f"缺少目标列 {', '.join(missing)}",
                               details={"columns": missing, "headers": headers}, **context,
                               fields=[f"dataset.columns.{c}" for c in missing])
            return self._result_failure(
                rule, dataset, data, lo, hi, range_unit, task_id, result_id,
                paper_record_value, paper_record,
                _empty_quality(), [error], result_version,
            )
        # Declared units, when supplied, are checked against the confirmed rule.
        declared = {str(c.get("name")): c for c in (dataset.get("columns") or []) if isinstance(c, Mapping)}
        for col, var in ((x_col, x_var), (y_col, y_var)):
            unit = declared.get(col, {}).get("declared_unit")
            if unit is not None and unit != var.get("unit"):
                raise CalculationFailure("unit_mismatch", f"列 {col} 的单位与规则不一致",
                                         details={"column": col, "data_unit": unit, "rule_unit": var.get("unit")},
                                         **context, fields=[f"dataset.columns[{col}].declared_unit"])

        csv_lines: list[int] | None = [] if data.source_kind == "csv" else None
        worksheet_rows: list[int] | None = [] if data.source_kind == "excel" else None

        quality = _empty_quality()
        selected: list[tuple[int, int, float, float]] = []
        for data_row, row in enumerate(rows, 1):
            physical_row = data.physical_row(data_row)
            try:
                x = _number(row.get(x_col), x_col)
            except ValueError:
                quality["out_of_range_invalid_values_ignored"] += 1
                continue
            in_range = lo <= x <= hi
            try:
                y_raw = row.get(y_col)
                if isinstance(y_raw, str) and not y_raw.strip():
                    raise ValueError
                y = _number(y_raw, y_col)
            except ValueError:
                if in_range:
                    quality["non_numeric_rows"].append(data_row)
                    if data.source_kind == "csv":
                        assert csv_lines is not None
                        csv_lines.append(physical_row)
                    else:
                        assert worksheet_rows is not None
                        worksheet_rows.append(physical_row)
                else:
                    quality["out_of_range_invalid_values_ignored"] += 1
                continue
            if y is None or not math.isfinite(y):
                if in_range:
                    if math.isnan(y):
                        quality["nan_rows"].append(data_row)
                    else:
                        quality["inf_rows"].append(data_row)
                else:
                    quality["out_of_range_invalid_values_ignored"] += 1
                continue
            if in_range:
                selected.append((data_row, physical_row, x, y))

        # Distinguish NaN/Inf from generic text by inspecting selected raw values.
        for data_row in list(quality["non_numeric_rows"]):
            physical_row = data.physical_row(data_row)
            raw_value = rows[data_row - 1].get(y_col, "")
            try:
                f = float(str(raw_value).strip())
            except (TypeError, ValueError):
                continue
            if math.isnan(f):
                quality["non_numeric_rows"].remove(data_row)
                if data.source_kind == "csv" and csv_lines is not None and physical_row in csv_lines:
                    csv_lines.remove(physical_row)
                if data.source_kind == "excel" and worksheet_rows is not None and physical_row in worksheet_rows:
                    worksheet_rows.remove(physical_row)
                quality["nan_rows"].append(data_row)
            elif math.isinf(f):
                quality["non_numeric_rows"].remove(data_row)
                if data.source_kind == "csv" and csv_lines is not None and physical_row in csv_lines:
                    csv_lines.remove(physical_row)
                if data.source_kind == "excel" and worksheet_rows is not None and physical_row in worksheet_rows:
                    worksheet_rows.remove(physical_row)
                quality["inf_rows"].append(data_row)

        quality["non_numeric_csv_lines"] = list(csv_lines or [])
        quality["non_numeric_worksheet_rows"] = list(worksheet_rows or [])
        quality["nan_csv_lines"] = [data.physical_row(r) for r in quality["nan_rows"]] if data.source_kind == "csv" else []
        quality["inf_csv_lines"] = [data.physical_row(r) for r in quality["inf_rows"]] if data.source_kind == "csv" else []
        quality["nan_worksheet_rows"] = [data.physical_row(r) for r in quality["nan_rows"]] if data.source_kind == "excel" else []
        quality["inf_worksheet_rows"] = [data.physical_row(r) for r in quality["inf_rows"]] if data.source_kind == "excel" else []

        def location_details(row_numbers: list[int], physical_rows: list[int]) -> dict[str, Any]:
            if data.source_kind == "excel":
                return {"rows": row_numbers, "worksheet_rows": physical_rows}
            return {"rows": row_numbers, "csv_lines": physical_rows}

        errors: list[dict[str, Any]] = []
        if quality["non_numeric_rows"]:
            errors.append(error_item(
                "non_numeric_value", "选区内目标列含无法转换的值",
                details=location_details(quality["non_numeric_rows"], csv_lines or worksheet_rows or []),
                **context, fields=[y_col]))
        if quality["nan_rows"]:
            nan_phys = [data.physical_row(r) for r in quality["nan_rows"]]
            errors.append(error_item("no_finite_values", "选区内目标列含 NaN 值",
                                     details=location_details(quality["nan_rows"], nan_phys),
                                     **context, fields=[y_col]))
        if quality["inf_rows"]:
            inf_phys = [data.physical_row(r) for r in quality["inf_rows"]]
            errors.append(error_item("no_finite_values", "选区内目标列含 Inf 值",
                                     details=location_details(quality["inf_rows"], inf_phys),
                                     **context, fields=[y_col]))
        if errors:
            return self._result_failure(rule, dataset, data, lo, hi, range_unit, task_id, result_id,
                                        paper_record_value, paper_record, quality, errors, result_version)
        if not selected:
            errors.append(error_item("empty_range", "筛选区间内没有数据点",
                                     details={"x_min": lo, "x_max": hi}, **context,
                                     fields=["range.x_min", "range.x_max"]))
            return self._result_failure(rule, dataset, data, lo, hi, range_unit, task_id, result_id,
                                        paper_record_value, paper_record, quality, errors, result_version)

        peak_data_row, peak_physical_row, peak_x, peak_y = max(selected, key=lambda item: item[3])
        reported = None
        if reported_value is not None:
            try:
                reported = _number(reported_value, "reported_value")
            except ValueError:
                raise CalculationFailure("reported_value_invalid", "论文报告值必须是有限数值", **context,
                                         fields=["reported_value"])
        result_id = result_id or self._result_id(task_id, rule_id, dataset_id, lo, hi)
        rows_used = [r[0] for r in selected]
        physical_used = [r[1] for r in selected]
        result = self._base_result(
            rule, dataset, data, result_id, task_id, lo, hi, range_unit,
            peak_x, peak_y, reported, paper_record_value, paper_record,
            rows_used, physical_used, quality, errors=[], status="computed",
            peak_data_row=peak_data_row, peak_physical_row=peak_physical_row,
            result_version=result_version,
        )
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
                result["errors"].append(error_item(
                    "relative_difference_undefined", "报告值为 0，无法定义相对差异",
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

    def _source_payload(self, rule: Mapping[str, Any], dataset: Mapping[str, Any], data: TabularData,
                        rows_used: list[int], physical_used: list[int]) -> dict[str, Any]:
        x_var, y_var = _axes(rule)
        x_col = str(x_var.get("source_column"))
        y_col = str(y_var.get("source_column"))
        source: dict[str, Any] = {
            "dataset_id": dataset.get("dataset_id"),
            "file": str(dataset.get("filename") or data.filename),
            "sha256": data.sha256,
            "source_kind": data.source_kind,
            "x_column": x_col,
            "y_column": y_col,
            "rows": rows_used,
            "row_range": [min(rows_used), max(rows_used)],
            "point_count": len(rows_used),
            "row_number_basis": "one_based_data_row_excluding_header",
            "csv_lines": None,
            "csv_line_number_basis": None,
            "worksheet": None,
            "worksheet_rows": None,
            "header_row": None,
            "cell_range": None,
        }
        if data.source_kind == "csv":
            source.update({
                "csv_lines": physical_used,
                "csv_line_number_basis": "one_based_csv_line_including_header",
            })
        else:
            source.update({
                "worksheet": data.worksheet,
                "worksheet_rows": physical_used,
                "header_row": data.header_row,
                "cell_range": data.cell_range(x_col, y_col, physical_used),
            })
        return source

    def _base_result(self, rule: Mapping[str, Any], dataset: Mapping[str, Any], data: TabularData,
                     result_id: str, task_id: str | None, lo: float, hi: float, range_unit: str,
                     peak_x: float | None, peak_y: float | None, reported: float | None,
                     paper_record_value: Any, paper_record: Mapping[str, Any] | None,
                     rows_used: list[int], physical_used: list[int],
                     quality: Mapping[str, Any], errors: list[dict[str, Any]], status: str = "computed",
                     peak_data_row: int | None = None, peak_physical_row: int | None = None,
                     result_version: int = 1) -> dict[str, Any]:
        x_var, y_var = _axes(rule)
        x_symbol = str((x_var or {}).get("symbol") or "x")
        y_symbol = str((y_var or {}).get("symbol") or "y")
        source = self._source_payload(rule, dataset, data, rows_used, physical_used) if rows_used else None
        try:
            paper_record_value_number = _number(paper_record_value, "paper_record_value", allow_none=True)
        except ValueError:
            paper_record_value_number = None
        result_value = None
        if peak_x is not None:
            result_value = {"peak_x": peak_x, "peak_y": peak_y, "unit": (y_var or {}).get("unit") or "unknown"}
            if x_symbol == "dt":
                result_value["peak_dt"] = peak_x
            if peak_data_row is not None:
                result_value["peak_data_row"] = peak_data_row
            if data.source_kind == "csv" and peak_physical_row is not None:
                result_value["peak_csv_line"] = peak_physical_row
            if data.source_kind == "excel" and peak_physical_row is not None:
                y_col = str(y_var.get("source_column"))
                result_value["peak_worksheet_row"] = peak_physical_row
                result_value["peak_cell"] = data.cell_ref(y_col, peak_physical_row)
        record_payload = dict(paper_record) if isinstance(paper_record, Mapping) else None
        return {
            "result_id": result_id,
            "task_id": task_id or str(rule.get("task_id") or "task_unknown"),
            "rule_id": rule.get("rule_id"),
            "dataset_id": dataset.get("dataset_id"),
            "status": status,
            "operation": "peak",
            "range": {"column": (x_var or {}).get("source_column") or x_symbol, "x_min": lo,
                      "x_max": hi, "unit": range_unit, "boundary": "closed"},
            "result": result_value,
            "reported_value": reported,
            "paper_record_value": paper_record_value_number,
            "paper_record": record_payload,
            "comparison_status": "uncompared",
            "difference": None,
            "source": source,
            "calculation": {
                "formula": str(rule.get("formula") or f"peak = max({y_symbol})"),
                "steps": [f"读取 {x_symbol} 和 {y_symbol} 列",
                          f"筛选 {lo} <= {x_symbol} <= {hi}",
                          f"取 {y_symbol} 最大值"],
            },
            "rule_source": rule.get("paper_source"),
            "errors": list(errors),
            "value_quality": dict(quality),
            "version": int(result_version),
            "created_at": _now_iso(),
            "superseded": False,
            "superseded_reason": None,
            "superseded_by": None,
        }

    def _result_failure(self, rule: Mapping[str, Any], dataset: Mapping[str, Any], data: TabularData,
                        lo: float, hi: float, range_unit: str, task_id: str | None,
                        result_id: str | None, paper_record_value: Any,
                        paper_record: Mapping[str, Any] | None,
                        quality: Mapping[str, Any], errors: list[dict[str, Any]],
                        result_version: int = 1) -> dict[str, Any]:
        result = self._base_result(
            rule, dataset, data,
            result_id or self._result_id(task_id, rule.get("rule_id"), dataset.get("dataset_id"), lo, hi),
            task_id, lo, hi, range_unit, None, None, None, paper_record_value, paper_record,
            [], [], quality, errors, status="not_evaluable", result_version=result_version)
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


__all__ = [
    "CALCULATOR_VERSION", "CalculationFailure", "DeterministicCalculator",
    "calculate_peak", "run_deterministic_calculation", "error_response",
]
