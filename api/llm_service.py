import asyncio
import json
import logging
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

import httpx
import yaml

from chat_exception import ChatException
from chat_repository import ChatEntry
from llm_result import LLMResult, ReasoningEffort, ToolDefinition

logger = logging.getLogger(__name__)

# Maps per-character effort levels to the OpenAI Chat Completions
# ``reasoning_effort`` parameter. OpenAI-compatible endpoints (including
# llama-server) accept "none" to disable reasoning.
_OPENAI_REASONING_EFFORT: Dict[ReasoningEffort, str] = {
    "off": "none",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
}

# Matches Gemma 4's reasoning channel block at the start of raw model output.
_GEMMA_THOUGHT_PATTERN = re.compile(
    r"^\s*<\|channel>thought\s*(.*?)<channel\|>(.*)$", flags=re.DOTALL
)
# Matches <think>...</think> blocks, including Qwen's unclosed opening form where
# the generation prompt already emitted "<think>\n".
_THINK_TAG_PATTERN = re.compile(
    r"^\s*(?:<think>\s*)?(.*?)</think>(.*)$", flags=re.DOTALL
)
# Trailing control tokens that llama-server's Muse parser can leak into
# reasoning_content when the model emits <|eot|> inside the to=self channel
# instead of switching via <|eom|> to to=user.
_TRAILING_REASONING_STOP_TOKEN = re.compile(r"(?:<\|eot\|>|<\|eom\|>)\s*$")


class _UpstreamHttp500Error(ChatException):
    """Internal marker for HTTP 500 errors from the upstream LLM endpoint (e.g. PEG failures)."""


def _extract_http_error_message(response: httpx.Response) -> str:
    """Extract a readable error message from an OpenAI/llama-server error response."""
    try:
        data = response.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"]).strip()
            if isinstance(err, str) and err.strip():
                return err.strip()
            for key in ("message", "detail"):
                val = data.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    except ValueError:
        pass
    text = response.text.strip()
    return text[:1000] if text else f"HTTP {response.status_code}"


def _format_http_500_result(message: str) -> LLMResult:
    """Build an error LLMResult whose angle brackets survive XML stripping in chat history."""
    safe_message = message.replace("<", "‹").replace(">", "›")
    return LLMResult(
        content=f"⚠️ HTTP 500 (LLM-Server): {safe_message}",
        total_tokens=0,
        is_error=True,
    )


class LLMService:
    """Client for OpenAI-compatible Chat Completions endpoints.

    Sampling parameters, context length, and KV-cache lifecycle are owned by the
    remote server (such as ``llama-server``). Per-call ``reasoning_effort`` is
    forwarded when configured.
    """

    def __init__(
        self,
        url: str,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 600.0,
    ) -> None:
        """Configure the service for an OpenAI-compatible Chat Completions URL.

        Args:
            url: Full endpoint URL, e.g. ``http://localhost:9931/v1/chat/completions``.
            api_key: Optional bearer token sent in the ``Authorization`` header.
            model: Optional model identifier included in the request payload.
            timeout: HTTP request timeout in seconds.
        """
        self._url: str = url
        self._api_key: Optional[str] = api_key
        self._model: Optional[str] = model
        self._timeout: float = timeout
        self._active_lock = threading.Lock()
        self._active_loop: Optional[asyncio.AbstractEventLoop] = None
        self._active_task: Optional[asyncio.Task[Any]] = None
        logger.debug("Configured OpenAI-compatible endpoint: %s", url)

    def abort_active_request(self) -> None:
        """Cancel the currently active async HTTP task to abort an in-flight request.

        Cancelling the task closes the underlying TCP connection immediately,
        signalling ``llama-server`` to stop slot generation and unblocking the
        waiting worker thread.
        """
        with self._active_lock:
            loop = self._active_loop
            task = self._active_task
        if loop is not None and task is not None and not loop.is_closed():
            logger.info("Aborting active LLM HTTP request to %s", self._url)
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass

    @staticmethod
    def split_reasoning(raw_content: str) -> Tuple[str, str]:
        """Separate an embedded reasoning block from the user-facing response text.

        Handles Gemma 4 channel blocks (``<|channel>thought...<channel|>``) as
        well as ``<think>...</think>`` blocks (including Qwen's form without an
        opening ``<think>`` tag).

        Returns:
            A ``(reasoning_content, content)`` tuple with both parts stripped.
        """
        if not raw_content:
            return "", ""

        gemma_match = _GEMMA_THOUGHT_PATTERN.match(raw_content)
        if gemma_match:
            return gemma_match.group(1).strip(), gemma_match.group(2).strip()

        think_match = _THINK_TAG_PATTERN.match(raw_content)
        if think_match:
            return think_match.group(1).strip(), think_match.group(2).strip()

        return "", raw_content.strip()

    @staticmethod
    def _normalize_tool_calls(tool_calls: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Normalize ``tool_calls`` argument encoding for OpenAI endpoints.

        OpenAI-compatible endpoints expect ``function.arguments`` as a JSON
        string. Returns copied entries so the caller's history is never mutated.
        """
        normalized: List[Dict[str, Any]] = []
        for tc in tool_calls:
            tc_copy = dict(tc)
            func = tc.get("function")
            if isinstance(func, dict):
                func_copy = dict(func)
                args = func_copy.get("arguments")
                if isinstance(args, dict):
                    func_copy["arguments"] = json.dumps(args, ensure_ascii=False)
                tc_copy["function"] = func_copy
            normalized.append(tc_copy)
        return normalized

    def _build_messages(
        self,
        system_prompt: str | None,
        chat_messages: List[ChatEntry],
        preserve_thinking: bool = False,
    ) -> List[Dict[str, Any]]:
        """Assemble the OpenAI-style messages list including reasoning and tool fields.

        When ``preserve_thinking`` is ``True``, stored ``reasoning_content`` is
        forwarded for every assistant message so prior reasoning stays in the
        prompt and keeps the KV cache intact across turns. When ``False``,
        reasoning from completed turns is omitted; only an in-progress ReAct
        tool-call turn (messages after the last user turn while the final entry
        is a tool result) retains its reasoning so the model can finish the
        current turn.
        """
        messages: List[Dict[str, Any]] = []
        if system_prompt is not None:
            messages.append({"role": "system", "content": system_prompt})

        # During an active tool-call continuation (history ends with a tool
        # result), keep reasoning for the current unfinished turn even when
        # preserve_thinking is disabled for past turns.
        active_tool_turn_start: Optional[int] = None
        if (
            not preserve_thinking
            and chat_messages
            and chat_messages[-1]["role"] == "tool"
        ):
            last_user_idx = -1
            for idx in range(len(chat_messages) - 1, -1, -1):
                if chat_messages[idx]["role"] == "user":
                    last_user_idx = idx
                    break
            active_tool_turn_start = last_user_idx + 1

        # Tool linkage fields are always forwarded so tool results resolve to
        # their preceding tool_calls.
        for idx, message in enumerate(chat_messages):
            entry: Dict[str, Any] = {
                "role": message["role"],
                "content": message["content"],
            }
            include_reasoning = preserve_thinking or (
                active_tool_turn_start is not None and idx >= active_tool_turn_start
            )
            reasoning = message.get("reasoning_content")  # type: ignore[attr-defined]
            if reasoning and include_reasoning:
                entry["reasoning_content"] = reasoning

            tool_calls = message.get("tool_calls")  # type: ignore[attr-defined]
            if tool_calls is not None:
                entry["tool_calls"] = self._normalize_tool_calls(tool_calls)

            for key in ("tool_call_id", "name"):
                value = message.get(key)  # type: ignore[attr-defined]
                if value is not None:
                    entry[key] = value
            messages.append(entry)

        return messages

    def _send_remote(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolDefinition],
        reasoning_effort: Optional[ReasoningEffort] = None,
        extra_payload: Optional[Dict[str, Any]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        """POST a chat completion request to the configured OpenAI-compatible URL.

        Sampling parameters are omitted because the server manages generation
        parameters for its loaded model. When ``reasoning_effort`` is provided,
        it is forwarded using OpenAI's parameter values (``"none"`` when set to
        ``"off"``); when ``None``, the field is omitted so the server default
        applies.
        """
        if cancel_event is not None and cancel_event.is_set():
            raise ChatException("Request cancelled.")

        payload: Dict[str, Any] = {
            "messages": messages,
        }
        if reasoning_effort is not None:
            payload["reasoning_effort"] = _OPENAI_REASONING_EFFORT[reasoning_effort]
        if self._model:
            payload["model"] = self._model
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if extra_payload:
            payload.update(extra_payload)

        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        async def _do_post() -> Dict[str, Any]:
            loop = asyncio.get_running_loop()
            current_task = asyncio.current_task()
            with self._active_lock:
                self._active_loop = loop
                self._active_task = current_task
            try:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError()
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        self._url,
                        json=payload,
                        headers=headers,
                    )
                    response.raise_for_status()
                    return response.json()
            finally:
                with self._active_lock:
                    if self._active_task is current_task:
                        self._active_loop = None
                        self._active_task = None

        try:
            return asyncio.run(_do_post())
        except asyncio.CancelledError as e:
            raise ChatException("Request cancelled.") from e
        except httpx.HTTPStatusError as e:
            if e.response is not None and e.response.status_code == 500:
                error_msg = _extract_http_error_message(e.response)
                logger.error("[ERROR] LLM endpoint returned HTTP 500: %s", error_msg)
                raise _UpstreamHttp500Error(error_msg) from e
            detail = e.response.text[:500] if e.response is not None else str(e)
            raise ChatException(
                f"LLM endpoint returned HTTP {e.response.status_code}: {detail}"
            ) from e
        except (httpx.RequestError, OSError) as e:
            if cancel_event is not None and cancel_event.is_set():
                raise ChatException("Request cancelled.") from e
            raise ChatException(f"Failed to reach LLM endpoint {self._url}: {e}") from e

    def _continue_after_reasoning_only(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ToolDefinition],
        initial_response: Dict[str, Any],
        initial_result: LLMResult,
        reasoning_effort: Optional[ReasoningEffort] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResult:
        """Recover the missing user-facing answer when a model stopped inside reasoning.

        Some reasoning models (such as Muse Glimmer via ``llama-server``)
        occasionally emit ``<|eot|>`` while still inside the reasoning channel
        instead of transitioning to the user channel, leaving ``content`` empty.
        Re-sending the already-computed reasoning with
        ``continue_final_message="content"`` forces the server's chat template
        into the user-facing content channel while preserving the reasoning
        prefix. If the endpoint does not support continuation, the original
        result is returned unchanged.
        """
        if cancel_event is not None and cancel_event.is_set():
            raise ChatException("Request cancelled.")

        choice_msg = initial_response["choices"][0].get("message") or {}
        raw_reasoning = (
            choice_msg.get("reasoning_content")
            or choice_msg.get("reasoning")
            or ""
        )
        # Strip only the leaked terminator so the remaining prefix matches the
        # server's cached tokens verbatim.
        prefill_reasoning = _TRAILING_REASONING_STOP_TOKEN.sub("", raw_reasoning)
        if not prefill_reasoning.strip():
            prefill_reasoning = initial_result.reasoning_content

        continuation_messages = [
            *messages,
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": prefill_reasoning,
            },
        ]
        logger.warning(
            "[WARN] Remote model produced reasoning without content; "
            "continuing into the content channel."
        )
        try:
            cont_response = self._send_remote(
                continuation_messages,
                tools,
                reasoning_effort=reasoning_effort,
                extra_payload={
                    "add_generation_prompt": False,
                    "continue_final_message": "content",
                },
                cancel_event=cancel_event,
            )
        except _UpstreamHttp500Error as e:
            return _format_http_500_result(str(e))
        except ChatException as e:
            if cancel_event is not None and cancel_event.is_set():
                raise
            logger.warning(
                "[WARN] Continuation into content channel failed; "
                "keeping initial response: %s",
                e,
            )
            return initial_result

        cont_result = self._parse_response(cont_response)
        return LLMResult(
            content=cont_result.content,
            total_tokens=cont_result.total_tokens or initial_result.total_tokens,
            reasoning_content=cont_result.reasoning_content or initial_result.reasoning_content,
            tool_calls=cont_result.tool_calls,
        )

    def _parse_response(self, response: Any) -> LLMResult:
        """Extract content, reasoning, tool calls, and token usage from a completion response."""
        if not isinstance(response, dict) or not response.get("choices"):
            raise ChatException("Invalid return type of chat message.")

        choice_msg = response["choices"][0].get("message") or {}
        raw_content = (choice_msg.get("content") or "").strip()
        raw_reasoning = (
            choice_msg.get("reasoning_content")
            or choice_msg.get("reasoning")
            or ""
        )
        reasoning_content = _TRAILING_REASONING_STOP_TOKEN.sub(
            "", raw_reasoning
        ).strip()

        # Fallback for endpoints that embed reasoning tags inside content rather
        # than returning a dedicated reasoning_content field.
        if not reasoning_content and raw_content:
            reasoning_content, content = self.split_reasoning(raw_content)
        else:
            content = raw_content

        tool_calls = choice_msg.get("tool_calls") or None
        usage = response.get("usage") or {}
        total_tokens = int(usage.get("total_tokens", 0))
        return LLMResult(
            content=content,
            total_tokens=total_tokens,
            reasoning_content=reasoning_content,
            tool_calls=tool_calls,
        )

    def send_messages(
        self,
        system_prompt: str | None,
        chat_messages: List[ChatEntry],
        tools: Optional[List[ToolDefinition]] = None,
        reasoning_effort: Optional[ReasoningEffort] = None,
        preserve_thinking: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResult:
        """Send a sequence of messages and return the structured model response.

        ``reasoning_effort`` is sent in the request payload when provided (with
        ``"off"`` mapped to ``"none"``) and omitted when ``None`` so the
        server's configured default applies.

        ``preserve_thinking`` controls whether stored ``reasoning_content``
        from past assistant messages is included in the outgoing message list.
        """
        if tools is None:
            tools = []

        messages = self._build_messages(
            system_prompt,
            chat_messages,
            preserve_thinking=preserve_thinking,
        )

        logger.info(
            "[INFO] Remote inferencing (%s, effort=%s, preserve_thinking=%s). History length: %d",
            self._url,
            reasoning_effort or "default",
            preserve_thinking,
            len(messages),
        )
        try:
            response = self._send_remote(
                messages,
                tools,
                reasoning_effort=reasoning_effort,
                cancel_event=cancel_event,
            )
        except _UpstreamHttp500Error as e:
            return _format_http_500_result(str(e))

        result = self._parse_response(response)
        if not result.content and result.reasoning_content and not result.tool_calls:
            result = self._continue_after_reasoning_only(
                messages,
                tools,
                response,
                result,
                reasoning_effort,
                cancel_event=cancel_event,
            )
        return result

    def get_tool_call(
        self,
        content: str,
        tool_calls: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict | None:
        """Extract structured tool call arguments from OpenAI tool_calls or raw output."""
        if tool_calls:
            first_call = tool_calls[0]
            func = first_call.get("function") or {}
            func_name = func.get("name")
            if func_name:
                raw_args = func.get("arguments", {})
                if isinstance(raw_args, str):
                    func_args = json.loads(raw_args) if raw_args.strip() else {}
                else:
                    func_args = raw_args or {}
                return {
                    "id": first_call.get("id"),
                    "func_name": func_name,
                    "func_args": func_args,
                }

        # Fallback: extract function name and JSON-like argument string from raw Gemma markup.
        tool_match = re.search(r"<\|tool_call>call:([^{]+)(\{.*?\})<tool_call\|>", content)
        if not tool_match:
            return None

        func_name = tool_match.group(1)
        func_args_str = tool_match.group(2)

        # Normalize YAML formatting for safe parsing.
        func_args_str = func_args_str.replace(":", ": ", 1)
        func_args_str = func_args_str.replace('<|"|>', '"')

        func_args = yaml.safe_load(func_args_str)
        return {"func_name": func_name, "func_args": func_args}

    def strip_tool_call(self, content: str) -> str:
        """Remove the raw tool call markup from a model response.

        The call is replayed to the model through the structured ``tool_calls``
        field of the assistant message, so leaving the markup in the text content
        as well would emit it a second time into the prompt.
        """
        return re.sub(r"<\|tool_call>.*?<tool_call\|>", "", content, flags=re.DOTALL).strip()
