"""Transparent model-layer refusal router (Phase 2).

Wraps a primary pydantic_ai model. When the primary returns a policy refusal
(a text decline with no tool call), the same request, with the full message
history, is re-issued to an uncensored fallback model and the fallback's
response is returned. The agent loop never sees the swap, and context is
preserved for free because request() already receives every message.

This covers the API (pydantic_ai) solver path. The subscription (Claude SDK)
path cannot be wrapped as a pydantic model and uses the swarm-level handoff
in ChallengeSwarm instead.
"""

from __future__ import annotations

import logging

from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.wrapper import WrapperModel

from backend.refusal import is_refusal

logger = logging.getLogger(__name__)


class FallbackRoutingModel(WrapperModel):
    """Primary model that falls back to an uncensored model on a refusal."""

    def __init__(self, primary: Model, fallback: Model, label: str = "fallback") -> None:
        super().__init__(primary)
        self._fallback = fallback
        self._label = label

    async def request(self, messages, model_settings, model_request_parameters) -> ModelResponse:
        resp = await self.wrapped.request(messages, model_settings, model_request_parameters)
        if self._is_refused(resp):
            logger.warning("Primary model refused, routing this step to %s", self._label)
            return await self._fallback.request(messages, model_settings, model_request_parameters)
        return resp

    @staticmethod
    def _is_refused(resp: ModelResponse) -> bool:
        """A refusal is a text decline with no tool call in the response."""
        had_tool = any(isinstance(p, ToolCallPart) for p in resp.parts)
        text = " ".join(
            p.content
            for p in resp.parts
            if isinstance(p, TextPart) and isinstance(p.content, str)
        )
        return is_refusal(text, had_tool_calls=had_tool)
