"""Authenticated, non-executing assistant intent interpretation endpoint."""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from harness.api.auth import require_principal
from harness.inference.gateway import DatabaseModelGateway, ModelProviderNotConfigured
from harness.inference.models import ChatMessage
from harness.inference.providers import ModelProviderError
from harness.security.models import PrincipalContext
from harness.specialists.registry import DEFAULT_SPECIALISTS

router = APIRouter(tags=["assistant"])
SPECIALIST_IDS = {profile.specialist_id for profile in DEFAULT_SPECIALISTS}
SYSTEM_PROMPT = """You classify an enterprise IT support request for a governed workflow.
Return exactly one JSON object with these keys:
- summary: a concise description of the requested outcome (string)
- intent: a short normalized intent label (string)
- suggested_specialist: one of the supplied specialist IDs (string)
- entities: an object containing only explicitly stated identifiers and values
Do not invent resource IDs, users, tenant names, permissions, approvals or facts.
Do not decide whether an action is authorized or approved.
Do not generate shell commands, scripts, code, HTTP requests or tool arguments.
Do not claim that an action was executed. Do not include hidden reasoning.
Specialists available by name: planner, inventory, people, access, policy, automation,
ticketing, knowledge. If no specialist is clearly appropriate, choose planner.
Output JSON only. No Markdown fences or additional text."""


class InterpretRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=8000)


class Interpretation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=1000)
    intent: str = Field(min_length=1, max_length=160)
    suggested_specialist: str = Field(min_length=2, max_length=96)
    entities: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


@router.post("/assistant/interpret")
async def interpret_request(
    payload: InterpretRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    """Interpret intent only; this endpoint cannot invoke tools or execute actions."""

    gateway: DatabaseModelGateway | None = getattr(request.app.state, "model_gateway", None)
    if gateway is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model inference is unavailable because the database/model runtime is not configured.",
        )
    runtime_configuration = getattr(request.app.state, "runtime_configuration", None)
    if runtime_configuration is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tenant runtime configuration is unavailable.",
        )
    try:
        await runtime_configuration.resolve_authorization_policy(principal)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active tenant user mapping is required for model inference.",
        ) from exc

    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="A non-empty message is required.")

    try:
        completion = await gateway.complete(
            principal=principal,
            messages=[
                ChatMessage(role="system", content=SYSTEM_PROMPT),
                ChatMessage(role="user", content=message),
            ],
            json_mode=True,
        )
    except ModelProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        interpreted = Interpretation.model_validate(json.loads(completion.content))
    except (ValueError, ValidationError, TypeError) as exc:
        raise HTTPException(
            status_code=502,
            detail="The configured model did not return the required structured interpretation.",
        ) from exc

    if interpreted.suggested_specialist not in SPECIALIST_IDS:
        raise HTTPException(
            status_code=502,
            detail="The model selected an unknown specialist; no workflow was started.",
        )

    availability = None
    try:
        snapshot = await runtime_configuration.load_snapshot(principal)
        availability = interpreted.suggested_specialist in snapshot.enabled_specialist_ids
    except Exception:
        # Interpretation is still safe to return, but live dispatch must remain unavailable.
        availability = False

    return {
        "interpretation": interpreted.model_dump(),
        "specialist_enabled": availability,
        "provider_id": completion.provider_id,
        "model_name": completion.model_name,
        "execution_started": False,
        "message": "Intent interpretation only. No specialist was dispatched and no tool was invoked.",
    }
