"""Pydantic v2 models mirroring contracts/*.schema.json."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "paperprobe-contract-0.1"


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
    export_not_allowed = "export_not_allowed"
    agent_write_forbidden = "agent_write_forbidden"
    internal_error = "internal_error"


Identifier = Annotated[str, Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")]
Sha256 = Annotated[str, Field(pattern=r"^[A-Fa-f0-9]{64}$")]


class Paper(ContractModel):
    paper_id: Identifier | None = None
    title: str = Field(min_length=1)
    doi: str | None
    file_sha256: Sha256 = Field(pattern=r"^[A-Fa-f0-9]{64}$")


class Target(ContractModel):
    type: Literal["figure", "table", "metric", "other"]
    label: str = Field(min_length=1)
    description: str = Field(min_length=1)


class DatasetReference(ContractModel):
    dataset_id: Identifier = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    filename: str = Field(min_length=1)
    sha256: Sha256


class Task(ContractModel):
    task_id: Identifier = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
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


class RevisionEvent(ContractModel):
    actor: str = Field(min_length=1)
    time: datetime
    action: str = Field(min_length=1)
    before: Any = None
    after: Any = None
    reason: str = Field(min_length=1)


class Rule(ContractModel):
    rule_id: Identifier = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    task_id: Identifier = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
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
    dataset_id: Identifier = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    filename: str = Field(min_length=1)
    sha256: Sha256
    media_type: Literal["text/csv"] = "text/csv"
    columns: list[DatasetColumn] = Field(min_length=1)
    row_count: int = Field(ge=0)
    source_kind: Literal["csv"] = "csv"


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
    peak_csv_row: int | None = Field(default=None, ge=1)


class Difference(ContractModel):
    absolute: float | None = Field(default=None, ge=0)
    relative_pct: float | None = Field(default=None, ge=0)
    relative_difference_undefined: bool
    tolerance: Tolerance | None


PositiveInt = Annotated[int, Field(ge=1)]


class ResultSource(ContractModel):
    dataset_id: Identifier
    file: str = Field(min_length=1)
    sha256: Sha256
    x_column: str = Field(min_length=1)
    y_column: str = Field(min_length=1)
    rows: list[PositiveInt] = Field(min_length=1)
    row_range: list[PositiveInt] = Field(min_length=2, max_length=2)
    point_count: int = Field(ge=0)
    row_number_basis: Literal["one_based_csv_line_including_header"]


class Calculation(ContractModel):
    formula: str = Field(min_length=1)
    steps: list[str] = Field(min_length=1)


class ValueQuality(ContractModel):
    non_numeric_rows: list[int]
    nan_rows: list[int]
    inf_rows: list[int]
    out_of_range_invalid_values_ignored: int = Field(ge=0)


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
    comparison_status: ComparisonStatus
    difference: Difference | None
    source: ResultSource | None
    calculation: Calculation
    rule_source: PaperSource
    errors: list["ErrorItem"]
    value_quality: ValueQuality


class EvidencePaper(ContractModel):
    title: str = Field(min_length=1)
    doi: str | None
    file_sha256: Sha256 = Field(pattern=r"^[A-Fa-f0-9]{64}$")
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
    rows: list[PositiveInt] = Field(min_length=1)
    row_range: list[PositiveInt] = Field(min_length=2, max_length=2)
    point_count: int = Field(ge=0)


class EvidenceValues(ContractModel):
    reported: float | None
    paper_record: float | None
    recomputed: float | None
    difference: Difference | None
    tolerance: Tolerance | None


class PaperRecord(ContractModel):
    record_id: str = Field(min_length=1)
    source: str | None = None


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
