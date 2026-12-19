"""Pydantic v2 models mirroring contracts/*.schema.json."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "paperprobe-contract-0.1"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TaskStatus(str, Enum):
    created = "created"
    needs_rule = "needs_rule"
    rule_confirmed = "rule_confirmed"
    ready_to_run = "ready_to_run"
    running = "running"
    computed = "computed"
    passed = "passed"
    different = "different"
    not_evaluable = "not_evaluable"
    suspended = "suspended"


class RuleStatus(str, Enum):
    extracted = "extracted"
    needs_context = "needs_context"
    confirmed = "confirmed"
    invalid = "invalid"


class ResultStatus(str, Enum):
    computed = "computed"
    passed = "passed"
    different = "different"
    not_evaluable = "not_evaluable"
    needs_context = "needs_context"


class ComparisonStatus(str, Enum):
    uncompared = "uncompared"
    passed = "passed"
    different = "different"
    undefined = "undefined"


class PaperFieldStatus(str, Enum):
    candidate = "candidate"
    modified = "modified"
    confirmed = "confirmed"
    suspended = "suspended"


class ErrorCode(str, Enum):
    invalid_request = "invalid_request"
    resource_not_found = "resource_not_found"
    task_state_conflict = "task_state_conflict"
    rule_not_found = "rule_not_found"
    rule_not_confirmed = "rule_not_confirmed"
    rule_needs_context = "rule_needs_context"
    invalid_rule = "invalid_rule"
    task_not_ready = "task_not_ready"
    dataset_not_found = "dataset_not_found"
    file_not_found = "file_not_found"
    unsupported_file_format = "unsupported_file_format"
    malformed_csv = "malformed_csv"
    malformed_excel = "malformed_excel"
    worksheet_not_found = "worksheet_not_found"
    header_row_invalid = "header_row_invalid"
    missing_column = "missing_column"
    non_numeric_value = "non_numeric_value"
    no_finite_values = "no_finite_values"
    empty_range = "empty_range"
    invalid_range = "invalid_range"
    unit_missing = "unit_missing"
    unit_mismatch = "unit_mismatch"
    reported_value_invalid = "reported_value_invalid"
    relative_difference_undefined = "relative_difference_undefined"
    unsupported_operation = "unsupported_operation"
    calculation_failed = "calculation_failed"
    evidence_incomplete = "evidence_incomplete"
    result_not_available = "result_not_available"
    result_not_current = "result_not_current"
    export_not_allowed = "export_not_allowed"
    agent_write_forbidden = "agent_write_forbidden"
    paper_record_not_found = "paper_record_not_found"
    paper_field_not_found = "paper_field_not_found"
    paper_field_not_confirmed = "paper_field_not_confirmed"
    paper_field_ambiguous = "paper_field_ambiguous"
    paper_field_invalid = "paper_field_invalid"
    internal_error = "internal_error"


Identifier = Annotated[str, Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")]
Sha256 = Annotated[str, Field(pattern=r"^[A-Fa-f0-9]{64}$")]
PositiveInt = Annotated[int, Field(ge=1)]
BBoxCoordinate = Annotated[float, Field(ge=0, allow_inf_nan=False)]
ScalarValue = str | int | float | None


class Paper(ContractModel):
    paper_id: Identifier | None = None
    title: str = Field(min_length=1)
    doi: str | None
    file_sha256: Sha256


class Target(ContractModel):
    type: Literal["figure", "table", "metric", "other"]
    label: str = Field(min_length=1)
    description: str = Field(min_length=1)


class DatasetReference(ContractModel):
    dataset_id: Identifier
    filename: str = Field(min_length=1)
    sha256: Sha256


class RevisionEvent(ContractModel):
    actor: str = Field(min_length=1)
    time: datetime
    action: str = Field(min_length=1)
    before: Any = None
    after: Any = None
    reason: str = Field(min_length=1)
    field_id: str | None = Field(default=None, min_length=1)


class Task(ContractModel):
    task_id: Identifier
    paper: Paper
    target: Target
    rule_id: Identifier | None
    data_sources: list[DatasetReference]
    record_id: str | None
    status: TaskStatus
    evidence_id: Identifier | None
    created_at: datetime
    updated_at: datetime
    contract_version: Literal["paperprobe-contract-0.1"] = CONTRACT_VERSION
    current_result_id: Identifier | None = None
    result_version: int = Field(default=0, ge=0)
    history: list[RevisionEvent] = Field(default_factory=list)


class Tolerance(ContractModel):
    type: Literal["relative", "absolute"]
    value: float = Field(ge=0, allow_inf_nan=False)
    unit: str = Field(min_length=1)


class Variable(ContractModel):
    symbol: str = Field(min_length=1)
    meaning: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    source_column: str = Field(min_length=1)


class PaperSource(ContractModel):
    document: str = Field(min_length=1)
    page: int = Field(ge=1)
    section: str = Field(min_length=1)
    figure: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class Rule(ContractModel):
    rule_id: Identifier
    task_id: Identifier
    target: str = Field(min_length=1)
    operation: Literal["peak"]
    formula: str = Field(min_length=1)
    formula_text: str = Field(min_length=1)
    variables: list[Variable] = Field(min_length=1)
    conditions: list[str]
    tolerance: Tolerance
    paper_source: PaperSource
    status: RuleStatus
    user_confirmed: bool
    confirmed_by: str | None
    confirmed_at: datetime | None
    version: int = Field(ge=1)
    revision_history: list[RevisionEvent]

    @model_validator(mode="after")
    def confirmation_consistent(self) -> "Rule":
        if self.status == RuleStatus.confirmed:
            if not self.user_confirmed or not self.confirmed_by or not self.confirmed_at:
                raise ValueError("confirmed rule requires user_confirmed, confirmed_by and confirmed_at")
        elif self.user_confirmed:
            raise ValueError("user_confirmed=true requires status=confirmed")
        return self


class DatasetColumn(ContractModel):
    name: str = Field(min_length=1)
    declared_unit: str | None
    data_type: Literal["number", "string", "boolean", "unknown"]


class Dataset(ContractModel):
    dataset_id: Identifier
    filename: str = Field(min_length=1)
    sha256: Sha256
    media_type: Literal["text/csv", XLSX_MEDIA_TYPE] = "text/csv"
    columns: list[DatasetColumn] = Field(min_length=1)
    row_count: int = Field(ge=0)
    source_kind: Literal["csv", "excel"] = "csv"
    sheet_name: str | None = Field(default=None, min_length=1)
    header_row: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def source_consistent(self) -> "Dataset":
        if self.source_kind == "csv":
            if self.media_type != "text/csv":
                raise ValueError("csv dataset requires media_type=text/csv")
            if self.sheet_name is not None:
                raise ValueError("csv dataset must not define sheet_name")
            if self.header_row is not None and self.header_row != 1:
                raise ValueError("csv dataset header_row must be 1 when provided")
        else:
            if self.media_type != XLSX_MEDIA_TYPE:
                raise ValueError("excel dataset requires xlsx media_type")
            if not self.sheet_name or self.header_row is None:
                raise ValueError("excel dataset requires sheet_name and header_row")
        return self


class ResultRange(ContractModel):
    column: str = Field(min_length=1)
    x_min: float
    x_max: float
    unit: str = Field(min_length=1)
    boundary: Literal["closed"]


class PeakValue(ContractModel):
    peak_x: float
    peak_y: float
    unit: str = Field(min_length=1)
    peak_dt: float | None = None
    peak_data_row: int | None = Field(default=None, ge=1)
    peak_csv_line: int | None = Field(default=None, ge=1)
    peak_worksheet_row: int | None = Field(default=None, ge=1)
    peak_cell: str | None = Field(default=None, min_length=2)


class Difference(ContractModel):
    absolute: float | None = Field(default=None, ge=0)
    relative_pct: float | None = Field(default=None, ge=0)
    relative_difference_undefined: bool
    tolerance: Tolerance | None


class ResultSource(ContractModel):
    dataset_id: Identifier
    file: str = Field(min_length=1)
    sha256: Sha256
    source_kind: Literal["csv", "excel"] = "csv"
    x_column: str = Field(min_length=1)
    y_column: str = Field(min_length=1)
    rows: list[PositiveInt] = Field(min_length=1)
    row_range: list[PositiveInt] = Field(min_length=2, max_length=2)
    point_count: int = Field(ge=0)
    row_number_basis: Literal["one_based_data_row_excluding_header"]
    csv_lines: list[PositiveInt] | None = Field(default=None, min_length=1)
    csv_line_number_basis: Literal["one_based_csv_line_including_header"] | None = None
    worksheet: str | None = Field(default=None, min_length=1)
    worksheet_rows: list[PositiveInt] | None = Field(default=None, min_length=1)
    header_row: int | None = Field(default=None, ge=1)
    cell_range: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def source_location_complete(self) -> "ResultSource":
        if self.source_kind == "csv":
            if self.csv_lines is None or self.csv_line_number_basis is None:
                raise ValueError("csv source requires csv_lines and csv_line_number_basis")
            if self.worksheet is not None or self.worksheet_rows is not None or self.cell_range is not None:
                raise ValueError("csv source must not define worksheet location fields")
        else:
            if not self.worksheet or not self.worksheet_rows or self.cell_range is None or self.header_row is None:
                raise ValueError("excel source requires worksheet, worksheet_rows, header_row and cell_range")
            if self.csv_lines is not None or self.csv_line_number_basis is not None:
                raise ValueError("excel source must not define csv line fields")
        physical_rows = self.csv_lines if self.source_kind == "csv" else self.worksheet_rows
        if physical_rows is not None and len(physical_rows) != len(self.rows):
            raise ValueError("physical source locations must align with data rows")
        return self


class Calculation(ContractModel):
    formula: str = Field(min_length=1)
    steps: list[str] = Field(min_length=1)


class ValueQuality(ContractModel):
    non_numeric_rows: list[PositiveInt]
    nan_rows: list[PositiveInt]
    inf_rows: list[PositiveInt]
    non_numeric_csv_lines: list[PositiveInt] = Field(default_factory=list)
    nan_csv_lines: list[PositiveInt] = Field(default_factory=list)
    inf_csv_lines: list[PositiveInt] = Field(default_factory=list)
    non_numeric_worksheet_rows: list[PositiveInt] = Field(default_factory=list)
    nan_worksheet_rows: list[PositiveInt] = Field(default_factory=list)
    inf_worksheet_rows: list[PositiveInt] = Field(default_factory=list)
    out_of_range_invalid_values_ignored: int = Field(ge=0)


class PaperRecordField(ContractModel):
    field_id: str = Field(min_length=1)
    label: str | None = None
    raw_value: ScalarValue = None
    current_value: ScalarValue = None
    unit: str | None = None
    value_type: Literal["number", "text", "unknown"] = "unknown"
    status: Literal["candidate", "modified", "confirmed", "suspended"] = "candidate"
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    bbox: list[BBoxCoordinate] | None = Field(default=None, min_length=4, max_length=4)
    source: str | None = None
    updated_at: datetime = Field(default_factory=_utcnow)
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None


class PaperRecord(ContractModel):
    record_id: str = Field(min_length=1)
    source: str | None = None
    field_id: str | None = Field(default=None, min_length=1)
    raw_value: ScalarValue = None
    confirmed_value: float | None = None
    unit: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    field_status: Literal["candidate", "modified", "confirmed", "suspended"] | None = None
    bbox: list[BBoxCoordinate] | None = Field(default=None, min_length=4, max_length=4)
    image_sha256: Sha256 | None = None
    image_filename: str | None = None
    fields: list[PaperRecordField] | None = None
    history: list[RevisionEvent] | None = None


class PaperRecordDocument(ContractModel):
    record_id: Identifier
    task_id: Identifier | None = None
    source: str | None = None
    image_sha256: Sha256 | None = None
    image_filename: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    fields: list[PaperRecordField] = Field(min_length=1)
    history: list[RevisionEvent] = Field(default_factory=list)


class Result(ContractModel):
    result_id: Identifier
    task_id: Identifier
    rule_id: Identifier
    dataset_id: Identifier
    status: ResultStatus
    operation: Literal["peak"]
    range: ResultRange
    result: PeakValue | None
    reported_value: float | None
    paper_record_value: float | None
    paper_record: PaperRecord | None = None
    comparison_status: ComparisonStatus
    difference: Difference | None
    source: ResultSource | None
    calculation: Calculation
    rule_source: PaperSource
    errors: list["ErrorItem"]
    value_quality: ValueQuality
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=_utcnow)
    superseded: bool = False
    superseded_reason: str | None = None
    superseded_by: Identifier | None = None


class EvidencePaper(ContractModel):
    title: str = Field(min_length=1)
    doi: str | None
    file_sha256: Sha256
    source: PaperSource


class EvidenceRule(ContractModel):
    formula: str = Field(min_length=1)
    variables: list[Variable]
    conditions: list[str]
    confirmed_by_user: Literal[True]
    confirmed_by: str = Field(min_length=1)
    confirmed_at: datetime
    version: int = Field(ge=1)


class EvidenceDataSource(ContractModel):
    dataset_id: Identifier
    filename: str = Field(min_length=1)
    sha256: Sha256
    source_kind: Literal["csv", "excel"] = "csv"
    rows: list[PositiveInt] = Field(default_factory=list)
    row_range: list[PositiveInt] = Field(default_factory=list, max_length=2)
    point_count: int = Field(ge=0)
    row_number_basis: Literal["one_based_data_row_excluding_header"] = "one_based_data_row_excluding_header"
    csv_lines: list[PositiveInt] | None = Field(default=None, min_length=1)
    csv_line_number_basis: Literal["one_based_csv_line_including_header"] | None = None
    worksheet: str | None = Field(default=None, min_length=1)
    worksheet_rows: list[PositiveInt] | None = Field(default=None, min_length=1)
    header_row: int | None = Field(default=None, ge=1)
    cell_range: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def source_location_complete(self) -> "EvidenceDataSource":
        if self.rows:
            if len(self.row_range) != 2:
                raise ValueError("row_range requires two values when rows are present")
            if self.source_kind == "csv":
                if self.csv_lines is None or self.csv_line_number_basis is None:
                    raise ValueError("csv source requires csv_lines and csv_line_number_basis")
                if self.worksheet is not None or self.worksheet_rows is not None or self.cell_range is not None:
                    raise ValueError("csv source must not define worksheet location fields")
            else:
                if not self.worksheet or not self.worksheet_rows or self.cell_range is None or self.header_row is None:
                    raise ValueError("excel source requires worksheet, worksheet_rows, header_row and cell_range")
                if self.csv_lines is not None or self.csv_line_number_basis is not None:
                    raise ValueError("excel source must not define csv line fields")
            physical_rows = self.csv_lines if self.source_kind == "csv" else self.worksheet_rows
            if physical_rows is not None and len(physical_rows) != len(self.rows):
                raise ValueError("physical source locations must align with data rows")
        elif self.row_range:
            raise ValueError("row_range must be empty when no rows were evaluated")
        return self


class EvidenceValues(ContractModel):
    reported: float | None
    paper_record: float | None
    recomputed: float | None
    difference: Difference | None
    tolerance: Tolerance | None


class Suspension(ContractModel):
    actor: str = Field(min_length=1)
    time: datetime
    reason: str = Field(min_length=1)
    retained_field: Literal["reported_value", "paper_record_value", "none"]
    retained_value: ScalarValue = None


class EvidenceVersions(ContractModel):
    schema_version: str = Field(min_length=1)
    contract_version: Literal["paperprobe-contract-0.1"]
    rule_version: str = Field(min_length=1)
    calculator_version: str = Field(min_length=1)


class Evidence(ContractModel):
    evidence_id: Identifier
    task_id: Identifier
    rule_id: Identifier
    dataset_id: Identifier
    paper: EvidencePaper
    rule: EvidenceRule
    data_source: EvidenceDataSource
    values: EvidenceValues
    paper_record: PaperRecord | None
    history: list[RevisionEvent]
    status: ResultStatus
    reason: str = Field(min_length=1)
    export_allowed: bool
    export_block_reason: str | None
    formal_result_export_allowed: bool = False
    formal_result_export_block_reason: str | None = None
    suspended: bool = False
    suspension: Suspension | None = None
    result_id: Identifier | None = None
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=_utcnow)
    superseded: bool = False
    superseded_reason: str | None = None
    superseded_by: Identifier | None = None
    versions: EvidenceVersions


class ErrorItem(ContractModel):
    code: ErrorCode
    message: str = Field(min_length=1)
    details: dict[str, Any]
    blocking: bool
    retryable: bool
    task_id: str | None
    rule_id: str | None
    dataset_id: str | None
    fields: list[str]


class ErrorResponse(ContractModel):
    error: ErrorItem


Result.model_rebuild()
