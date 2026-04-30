from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Tuple

# Valid reasoning effort levels selectable per character. "off" disables
# reasoning (translated to OpenAI's "none" on the endpoint). Leaving reasoning
# effort unset (None) omits the parameter so the server's configured default
# applies.
ReasoningEffort = Literal["off", "low", "medium", "high", "xhigh"]
REASONING_EFFORT_LEVELS: Tuple[ReasoningEffort, ...] = ("off", "low", "medium", "high", "xhigh")

# OpenAI Chat Completions tool schema dictionary (type="function", function={...}).
ToolDefinition = Dict[str, Any]


@dataclass(frozen=True)
class LLMResult:
    """Structured result of a single LLM inference call.

    Carries the cleaned assistant text, optional reasoning trace, optional
    structured tool calls, and usage metadata that the frontend uses to surface
    how full the model context currently is.

    Attributes:
        content: The stripped user-facing assistant text returned by the model.
        total_tokens: Combined prompt and completion token count as reported
            by the underlying runtime's usage statistics. Approximates the
            number of tokens that the next inference call will carry in its
            context window.
        reasoning_content: The model's extracted reasoning/thinking text without
            surrounding channel or think tags. Empty when no reasoning was
            produced.
        tool_calls: Optional list of structured OpenAI-style tool call objects
            returned directly by the inference backend.
    """

    content: str
    total_tokens: int
    reasoning_content: str = ""
    tool_calls: Optional[List[Dict[str, Any]]] = None
    is_error: bool = False
