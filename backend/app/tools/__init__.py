"""Read-only Agent tool adapters for PaperProbe-LabTrace."""

from .verification_tools import (
    explain_verification_result,
    get_verification_result,
    get_verification_task,
)

__all__ = [
    "get_verification_task",
    "get_verification_result",
    "explain_verification_result",
]
