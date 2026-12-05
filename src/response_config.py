"""Load application-owned settings for the OpenAI Responses API."""

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any


class ResponseConfigError(ValueError):
    """The bot cannot start with the supplied response configuration."""


# Only request-body settings are configurable. SDK escape hatches such as
# extra_body could otherwise override input/history or reintroduce prompt.
_ALLOWED_FIELDS = {
    "model",
    "instructions",
    "input",
    "tools",
    "tool_choice",
    "parallel_tool_calls",
    "reasoning",
    "text",
    "temperature",
    "top_p",
    "top_logprobs",
    "max_output_tokens",
    "max_tool_calls",
    "include",
    "metadata",
    "service_tier",
    "truncation",
    "prompt_cache_key",
    "prompt_cache_retention",
    "safety_identifier",
    "store",
    "stream",
    "background",
}


def _require_text(value: Any, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ResponseConfigError(f"{field} must be a non-empty string.")


def _validate_input(messages: Any) -> None:
    if not isinstance(messages, list):
        raise ResponseConfigError("input must be a list of initial messages.")
    for message in messages:
        if not isinstance(message, dict):
            raise ResponseConfigError("Each input message must be a JSON object.")
        if message.get("role") not in ("system", "developer", "user", "assistant"):
            raise ResponseConfigError("Each input message must have a supported message role.")
        if message.get("type", "message") != "message":
            raise ResponseConfigError(
                "input supports initial messages, not stored response items."
            )
        content = message.get("content")
        if isinstance(content, str):
            _require_text(content, "input content")
        elif isinstance(content, list) and content:
            for part in content:
                if not isinstance(part, dict):
                    raise ResponseConfigError("input content parts must be JSON objects.")
                _require_text(part.get("type"), "input content type")
        else:
            raise ResponseConfigError("input content must be text or a non-empty content list.")


def _validate_tools(tools: Any) -> None:
    if not isinstance(tools, list):
        raise ResponseConfigError("tools must be a JSON array.")
    for tool in tools:
        if not isinstance(tool, dict):
            raise ResponseConfigError("Each tool must be a JSON object.")
        _require_text(tool.get("type"), "tool type")
        if tool["type"] == "file_search":
            store_ids = tool.get("vector_store_ids")
            if not isinstance(store_ids, list) or not store_ids:
                raise ResponseConfigError("file_search requires non-empty vector_store_ids.")
            for store_id in store_ids:
                _require_text(store_id, "vector_store_id")


def _validate_options(config: dict[str, Any]) -> None:
    for field in ("reasoning", "text", "metadata"):
        if field in config and not isinstance(config[field], dict):
            raise ResponseConfigError(f"{field} must be a JSON object.")
    if "include" in config:
        if not isinstance(config["include"], list):
            raise ResponseConfigError("include must be a JSON array.")
        for value in config["include"]:
            _require_text(value, "include entry")
    if "parallel_tool_calls" in config and type(config["parallel_tool_calls"]) is not bool:
        raise ResponseConfigError("parallel_tool_calls must be a JSON boolean.")
    for field, required in (("store", True), ("stream", False), ("background", False)):
        if field in config and config[field] is not required:
            raise ResponseConfigError(f"{field} must be {str(required).lower()} for this bot.")


def _reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


@lru_cache(maxsize=1)
def load_response_config(path: str | Path) -> dict[str, Any]:
    """Read and validate once per process; restart after editing the file."""
    try:
        config = json.loads(
            Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except OSError:
        raise ResponseConfigError(
            "Cannot read OPENAI_REQUEST_CONFIG_FILE. Copy examples/openai_request.example.json "
            "to data/openai_request.json and restore the previous model, instructions and tools. "
            "PROMPT_ID is no longer supported. See docs/MIGRATION_GUIDE.md."
        ) from None
    except (ValueError, UnicodeError):
        raise ResponseConfigError(
            "OPENAI_REQUEST_CONFIG_FILE must contain valid UTF-8 JSON."
        ) from None

    if not isinstance(config, dict):
        raise ResponseConfigError("OpenAI request configuration must be a JSON object.")
    unsupported = config.keys() - _ALLOWED_FIELDS
    if unsupported:
        raise ResponseConfigError(
            f"Unsupported OpenAI request fields: {', '.join(sorted(unsupported))}. "
            "Remove saved prompt references and let the bot manage conversation history."
        )
    _require_text(config.get("model"), "model")
    _require_text(config.get("instructions"), "instructions")
    _validate_input(config.get("input", []))
    _validate_tools(config.get("tools", []))
    _validate_options(config)
    config["store"] = True  # Required by the bot's previous_response_id chain.
    return config


def build_response_params(
    config: dict[str, Any], message_text: str, previous_response_id: str | None = None
) -> dict[str, Any]:
    """Keep instructions/tools on every turn without replaying saved history."""
    params = deepcopy(config)
    initial_input = params.pop("input", [])
    params["input"] = [] if previous_response_id else initial_input
    params["input"].append({"role": "user", "content": message_text})
    if previous_response_id:
        params["previous_response_id"] = previous_response_id
    return params
