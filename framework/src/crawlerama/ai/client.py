"""Thin wrapper around the Anthropic SDK: one place for model, effort, fallbacks and errors."""

from __future__ import annotations

from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel

from crawlerama.config import Effort, Settings

SchemaT = TypeVar("SchemaT", bound=BaseModel)

# Lets the API re-run a request on another model when a safety classifier declines it,
# instead of failing the whole run.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(RuntimeError):
    """A model call failed in a way the user should read about."""


class AIClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: anthropic.AsyncAnthropic | None = None

    async def converse(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        effort: Effort,
    ) -> Any:
        """Run one turn of a tool-use conversation and return the assistant message."""
        return await self._request(
            system=system,
            messages=messages,
            tools=tools,
            max_tokens=16_000,
            output_config={"effort": effort},
            # The conversation only ever grows, so each turn reuses the previous prefix.
            cache_control={"type": "ephemeral"},
        )

    async def generate(
        self, *, system: str, prompt: str, schema: type[SchemaT], effort: Effort
    ) -> SchemaT:
        """Return a response validated against ``schema``."""
        message = await self._request(
            system=system,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=64_000,
            output_config={"effort": effort},
            output_format=schema,
        )
        if message.parsed_output is None:
            raise AIError("The model returned no structured output.")
        return message.parsed_output

    async def _request(self, **kwargs: Any) -> Any:
        try:
            if self._client is None:
                self._client = anthropic.AsyncAnthropic()
            # Streaming keeps long generations clear of HTTP timeouts.
            async with self._client.beta.messages.stream(
                model=self._settings.model,
                betas=[_FALLBACK_BETA],
                fallbacks="default",
                **kwargs,
            ) as stream:
                message = await stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise AIError(
                "Claude rejected the credentials. Run `ant auth login` or set ANTHROPIC_API_KEY "
                "in .env, then restart Crawlerama."
            ) from error
        except anthropic.PermissionDeniedError as error:
            raise AIError(
                f"This account cannot use {self._settings.model}: {error.message}"
            ) from error
        except anthropic.NotFoundError as error:
            raise AIError(f"Unknown model '{self._settings.model}': {error.message}") from error
        except anthropic.RateLimitError as error:
            raise AIError("Claude rate limit reached. Wait a moment and try again.") from error
        except anthropic.APIStatusError as error:
            raise AIError(f"Claude API error {error.status_code}: {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise AIError("Could not reach the Claude API. Check the network.") from error
        except anthropic.AnthropicError as error:
            # Raised before any request when no credentials can be found at all.
            raise AIError(
                f"Claude is not configured ({error}). Run `ant auth login` or set "
                "ANTHROPIC_API_KEY in .env, then restart Crawlerama."
            ) from error

        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            raise AIError(f"The model declined this request (category: {category}).")
        if message.stop_reason == "max_tokens":
            raise AIError("The model's response was cut off at the output limit.")
        return message
