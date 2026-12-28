"""Async Gemini Interactions API adapter and its testable client interface."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from google import genai


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GEMINI_MAX_OUTPUT_TOKENS = 1024
DEFAULT_GEMINI_REQUEST_TIMEOUT_SECONDS = 15.0
MAX_TRANSIENT_RETRIES = 2
RETRY_BASE_DELAY_SECONDS = 0.8
_FAILED_INTERACTION_STATUSES = frozenset({"failed", "cancelled", "budget_exceeded"})
_TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
LOGGER = logging.getLogger("karen.assistant")


def default_thinking_level_for_model(model: str) -> str:
    return "minimal" if "flash-lite" in model.lower() else "low"


@dataclass(frozen=True)
class FunctionCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class InteractionResponse:
    id: str
    output_text: str | None
    function_calls: tuple[FunctionCall, ...] = ()


class InteractionError(Exception):
    def __init__(self, message: str, *, is_invalid_previous_id: bool = False) -> None:
        super().__init__(message)
        self.is_invalid_previous_id = is_invalid_previous_id


class InteractionClient(Protocol):
    async def create(
        self,
        *,
        model: str,
        input: Any,
        system_instruction: str,
        tools: list[dict[str, Any]],
        previous_interaction_id: str | None = None,
    ) -> InteractionResponse: ...

    async def aclose(self) -> None: ...


def _extract_http_status(exc: Exception) -> int | None:
    status = getattr(exc, "code", None)
    if status is None:
        status = getattr(exc, "status_code", None)
    return status if isinstance(status, int) and not isinstance(status, bool) else None


def _is_transient_api_error(exc: Exception) -> bool:
    status = _extract_http_status(exc)
    return status in _TRANSIENT_HTTP_STATUSES


def _is_invalid_previous_id_error(exc: Exception | str) -> bool:
    if not isinstance(exc, str):
        status = _extract_http_status(exc)
        if status in (400, 404):
            return True
    message = str(exc).lower()
    return "interaction" in message and any(
        marker in message for marker in ("not found", "expired", "invalid", "does not exist")
    )


def _format_interaction_errors(errors: Any) -> str:
    if not errors:
        return ""
    if isinstance(errors, (str, dict)):
        items: list[Any] = [errors]
    elif isinstance(errors, (list, tuple, set)):
        items = list(errors)
    else:
        items = [errors]

    parts: list[str] = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = str(item.get("message") or item.get("detail") or item).strip()
        else:
            msg = getattr(item, "message", None)
            text = str(msg if msg is not None else item).strip()
        if text:
            parts.append(text)
    return "; ".join(parts)


class GeminiInteractionClient:
    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = DEFAULT_GEMINI_REQUEST_TIMEOUT_SECONDS,
        thinking_level: str | None = None,
        max_output_tokens: int = DEFAULT_GEMINI_MAX_OUTPUT_TOKENS,
        max_transient_retries: int = MAX_TRANSIENT_RETRIES,
        retry_base_delay_seconds: float = RETRY_BASE_DELAY_SECONDS,
        sdk_client: Any | None = None,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._thinking_level = thinking_level
        self._max_output_tokens = max_output_tokens
        self._max_transient_retries = max(0, max_transient_retries)
        self._retry_base_delay_seconds = max(0.0, retry_base_delay_seconds)
        if sdk_client is not None:
            self._client = sdk_client
        else:
            self._client = genai.Client(
                api_key=api_key,
                http_options={
                    "timeout": int(timeout_seconds * 1000),
                    "retry_options": {"attempts": 1},
                },
            )

    def __repr__(self) -> str:
        return (
            f"GeminiInteractionClient(timeout_seconds={self._timeout_seconds!r}, "
            f"thinking_level={self._thinking_level!r}, "
            f"max_output_tokens={self._max_output_tokens!r})"
        )

    async def create(
        self,
        *,
        model: str,
        input: Any,
        system_instruction: str,
        tools: list[dict[str, Any]],
        previous_interaction_id: str | None = None,
    ) -> InteractionResponse:
        thinking_level = self._thinking_level or default_thinking_level_for_model(model)
        kwargs: dict[str, Any] = {
            "model": model,
            "input": input,
            "system_instruction": system_instruction,
            **({"tools": tools} if tools else {}),
            "generation_config": {
                "thinking_level": thinking_level,
                "max_output_tokens": self._max_output_tokens,
            },
            "timeout": self._timeout_seconds,
        }
        if previous_interaction_id is not None:
            kwargs["previous_interaction_id"] = previous_interaction_id

        interaction: Any = None
        for attempt in range(self._max_transient_retries + 1):
            try:
                interaction = await self._client.aio.interactions.create(**kwargs)
                break
            except InteractionError:
                raise
            except Exception as exc:
                if attempt < self._max_transient_retries and _is_transient_api_error(exc):
                    delay = self._retry_base_delay_seconds * (2**attempt)
                    LOGGER.warning(
                        "Gemini API tạm trả lỗi HTTP %s (lần %d/%d); thử lại sau %.1fs.",
                        _extract_http_status(exc),
                        attempt + 1,
                        self._max_transient_retries + 1,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                is_invalid = previous_interaction_id is not None and _is_invalid_previous_id_error(exc)
                raise InteractionError(
                    str(exc) or exc.__class__.__name__,
                    is_invalid_previous_id=is_invalid,
                ) from exc

        calls: list[FunctionCall] = []
        for step in getattr(interaction, "steps", None) or ():
            if getattr(step, "type", None) == "function_call":
                raw_args = getattr(step, "arguments", None)
                arguments = dict(raw_args) if isinstance(raw_args, dict) else {}
                calls.append(
                    FunctionCall(
                        id=str(getattr(step, "id", None) or ""),
                        name=str(getattr(step, "name", None) or ""),
                        arguments=arguments,
                    )
                )

        output_text = getattr(interaction, "output_text", None)
        raw_status = getattr(interaction, "status", None)
        status = getattr(raw_status, "value", raw_status)
        errors = getattr(interaction, "errors", None)
        has_output_text = isinstance(output_text, str) and bool(output_text.strip())
        if status in _FAILED_INTERACTION_STATUSES or (bool(errors) and not has_output_text and not calls):
            error_text = _format_interaction_errors(errors)
            is_invalid = (
                previous_interaction_id is not None
                and bool(error_text)
                and _is_invalid_previous_id_error(error_text)
            )
            if error_text and status:
                message = f"Interaction {status}: {error_text}"
            elif error_text:
                message = error_text
            else:
                message = f"Interaction ended with status '{status}'"
            raise InteractionError(message, is_invalid_previous_id=is_invalid)

        return InteractionResponse(
            id=str(getattr(interaction, "id", None) or ""),
            output_text=output_text,
            function_calls=tuple(calls),
        )

    async def aclose(self) -> None:
        aio = getattr(self._client, "aio", None)
        try:
            if aio is not None and hasattr(aio, "aclose"):
                await aio.aclose()
        finally:
            if hasattr(self._client, "close"):
                self._client.close()
