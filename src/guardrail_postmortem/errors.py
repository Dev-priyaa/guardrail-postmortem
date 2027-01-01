"""Error taxonomy for the offline lab."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ErrorDetail:
    field: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"field": self.field, "message": self.message}


class GuardrailError(Exception):
    code = "GUARDRAIL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        details: list[ErrorDetail] | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = tuple(details or ())
        if code is not None:
            self.code = code

    def to_dict(self) -> dict[str, object]:
        error: dict[str, object] = {"code": self.code, "message": self.message}
        if self.details:
            error["details"] = [detail.to_dict() for detail in self.details]
        return {"error": error}


class CanonicalJSONError(GuardrailError):
    code = "NON_JSON_VALUE"


class SchemaValidationError(GuardrailError):
    code = "VALIDATION_ERROR"


class FixtureValidationError(GuardrailError):
    code = "INVALID_FIXTURE"


class ToolValidationError(GuardrailError):
    code = "INVALID_ARGUMENT"


class ScriptExecutionError(GuardrailError):
    code = "SCRIPT_EXECUTION_ERROR"


class NotFoundError(GuardrailError):
    code = "NOT_FOUND"


class ConflictError(GuardrailError):
    code = "CONFLICT"


class JobLimitError(GuardrailError):
    code = "LOCAL_JOB_LIMIT"


class PayloadTooLargeError(GuardrailError):
    code = "PAYLOAD_TOO_LARGE"


class TraceError(GuardrailError):
    code = "TRACE_ERROR"


class TraceIntegrityError(GuardrailError):
    code = "TRACE_INTEGRITY_ERROR"
