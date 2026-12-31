"""Independent readback verification registry."""

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict


class VerificationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    verified: bool
    summary: str
    evidence: dict[str, Any]


class Verifier(Protocol):
    async def verify(
        self, *, payload: dict[str, Any], operation_result: dict[str, Any]
    ) -> VerificationResult: ...


class VerificationUnavailable(RuntimeError):
    pass


class VerificationFailed(RuntimeError):
    pass


class VerificationRegistry:
    def __init__(self) -> None:
        self._verifiers: dict[str, Verifier] = {}

    def register(self, tool_id: str, verifier: Verifier) -> None:
        if tool_id in self._verifiers:
            raise ValueError(f"Verifier already registered for: {tool_id}")
        self._verifiers[tool_id] = verifier

    def get(self, tool_id: str) -> Verifier:
        try:
            return self._verifiers[tool_id]
        except KeyError as exc:
            raise VerificationUnavailable(
                f"No independent verifier is configured for state-changing tool: {tool_id}"
            ) from exc
