import json
import logging
import re
import yaml
from typing import Any, Dict, List, Optional, Tuple
import httpx
from llama_cpp import GGML_TYPE_Q8_0, ChatCompletionTool, Llama

from chat_exception import ChatException
from chat_repository import ChatEntry
from llm_result import LLMResult, ReasoningEffort

logger = logging.getLogger(__name__)

# Maps per-character effort levels to the OpenAI Chat Completions
# ``reasoning_effort`` parameter. OpenAI-compatible endpoints (including
# llama-server) accept "none" to disable reasoning.
_OPENAI_REASONING_EFFORT: Dict[ReasoningEffort, str] = {
    "off": "none",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh"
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


class LLMService:
    """Abstracts LLM inference behind a unified interface.

    Supports both direct local GGUF inference via ``llama_cpp`` and remote
    OpenAI-compatible Chat Completions endpoints (via :meth:`from_url`).
    """

    def __init__(
        self,
        model_path: str,
        n_ctx: int = 16384,
        n_gpu_layers: int = -1,
        enable_thinking: bool = True,
    ) -> None:
        """Load a local GGUF model and patch its chat handler with the reasoning toggle.

        n_gpu_layers: -1 offloads all layers to GPU (only safe if the full model fits).
        For a 70B model on 32 GB VRAM, set this to a partial count (e.g. ~50 for Q4_K_M).
        enable_thinking: initial reasoning state. Can be toggled later at runtime.
        """
        self._url: Optional[str] = None
        self._api_key: Optional[str] = None
        self._model: Optional[str] = None
        self._timeout: float = 600.0

        self._llm: Optional[Llama] = Llama(
            model_path=model_path,
            n_gpu_layers=n_gpu_layers,
            n_ctx=n_ctx,
            n_batch=1024,
            last_n_tokens_size=512,
            flash_attn=True,
            swa_full=False,
            verbose=False,
            type_k=GGML_TYPE_Q8_0,
            type_v=GGML_TYPE_Q8_0,
        )

        # Capture the model's original (unwrapped) chat handler exactly once.
        # Toggling reasoning re-wraps this base handler, so repeated toggles never
        # stack wrappers on top of each other.
        self._base_chat_handler = (
            self._llm.chat_handler
            or self._llm._chat_handlers.get(str(self._llm.chat_format)) # pylint: disable=protected-access
            or llama_chat_format.get_chat_completion_handler(self._llm.chat_format) # pylint: disable=undefined-variable # type: ignore
        )

        # Detect sliding-window attention (SWA). With ``swa_full=False`` the SWA
        # layers only keep a partial KV ring buffer, so reusing the prefix cache
        # *across turns* (when the sequence changes in the middle) reads stale
        # window entries and the model loses coherence. For SWA models we
        # therefore force a full recompute at the start of every turn instead of
        # relying on the (here incorrect) cross-turn prefix reuse. Full-attention
        # models keep the fast reuse path.
        self._is_swa = any(
            key.endswith("attention.sliding_window") for key in self._llm.metadata
        )
        logger.info(
            "Model loaded (n_ctx=%d, sliding_window_attention=%s).",
            n_ctx, self._is_swa,
        )

        self.enable_thinking(enable_thinking)

    @classmethod
    def from_url(
        cls,
        url: str,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 600.0,
    ) -> "LLMService":
        """Create an LLMService connected to an OpenAI-compatible Chat Completions URL.

        Sampling parameters, context length, and KV-cache lifecycle are owned
        by the remote server, so local overrides are intentionally ignored.
        Per-call ``reasoning_effort`` is forwarded via the OpenAI
        ``reasoning_effort`` request parameter.

        Args:
            url: Full endpoint URL, e.g. ``http://localhost:9931/v1/chat/completions``.
            api_key: Optional bearer token sent in the ``Authorization`` header.
            model: Optional model identifier included in the request payload.
            timeout: HTTP request timeout in seconds.
        """
        instance = cls.__new__(cls)
        instance._llm = None
        instance._base_chat_handler = None
        instance._is_swa = False
        instance._url = url
        instance._api_key = api_key
        instance._model = model
        instance._timeout = timeout
        logger.info("Configured OpenAI-compatible endpoint: %s", url)
        return instance

    @property
    def is_remote(self) -> bool:
        """Return True when backed by an OpenAI-compatible HTTP endpoint."""
        return self._url is not None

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

    def enable_thinking(self, enable_thinking: bool) -> None:
        """Toggle the model's reasoning output at runtime.

        No-op when using an OpenAI-compatible endpoint, where the server manages
        reasoning configuration. For local GGUF models, re-wraps the original
        chat handler so the change takes effect on the next inference call.
        """
        if self._llm is None:
            return

        base_chat_handler = self._base_chat_handler

        def chat_handler_with_thinking(*args, **kwargs):
            return base_chat_handler(*args, **{"enable_thinking": enable_thinking, **kwargs})

        self._llm.chat_handler = chat_handler_with_thinking

    def get_metadata(self) -> Dict:
        """Return the metadata dictionary from the underlying LLM instance.

        Returns an empty dictionary for remote OpenAI-compatible endpoints.
        """
        if self._llm is None:
            return {}
        return self._llm.metadata

    def reset(self) -> None:
        """Reset the local model state and clear its KV cache.

        No-op for remote OpenAI-compatible endpoints, where the server manages
        the KV cache.
        """
        if self._llm is None:
            return
        self._llm.reset()
        logger.info("KV cache resetted")

    def _normalize_tool_calls(
        self, tool_calls: List[Dict[str, Any]], for_remote: bool
    ) -> List[Dict[str, Any]]:
        """Normalize ``tool_calls`` argument encoding for the active backend.

        OpenAI-compatible endpoints expect ``function.arguments`` as a JSON
        string, whereas local ``llama_cpp`` Jinja chat templates expect a dict.
        Returns copied entries so the caller's history is never mutated.
        """
        normalized: List[Dict[str, Any]] = []
        for tc in tool_calls:
            tc_copy = dict(tc)
            func = tc.get("function")
            if isinstance(func, dict):
                func_copy = dict(func)
                args = func_copy.get("arguments")
                if for_remote and isinstance(args, dict):
                    func_copy["arguments"] = json.dumps(args, ensure_ascii=False)
                elif not for_remote and isinstance(args, str):
                    try:
                        func_copy["arguments"] = json.loads(args) if args.strip() else {}
                    except json.JSONDecodeError:
                        pass
                tc_copy["function"] = func_copy
            normalized.append(tc_copy)
        return normalized

    def _build_messages(
        self,
        system_prompt: str | None,
        chat_messages: List[ChatEntry],
        for_remote: bool,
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
                entry["tool_calls"] = self._normalize_tool_calls(tool_calls, for_remote)

            for key in ("tool_call_id", "name"):
                value = message.get(key)  # type: ignore[attr-defined]
                if value is not None:
                    entry[key] = value
            messages.append(entry)

        return messages

    def _send_remote(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ChatCompletionTool],
        reasoning_effort: Optional[ReasoningEffort] = None,
        extra_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """POST a chat completion request to the configured OpenAI-compatible URL.

        Sampling parameters are intentionally omitted because the server is
        already started with the appropriate parameters for its loaded model.
        When ``reasoning_effort`` is provided, it is forwarded using OpenAI's
        parameter values (``"none"`` when set to ``"off"``); when ``None``,
        the field is omitted so the server's configured default applies.
        """
        assert self._url is not None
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

        try:
            response = httpx.post(
                self._url,
                json=payload,
                headers=headers,
                timeout=self._timeout,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            detail = e.response.text[:500] if e.response is not None else str(e)
            raise ChatException(
                f"LLM endpoint returned HTTP {e.response.status_code}: {detail}"
            ) from e
        except httpx.RequestError as e:
            raise ChatException(f"Failed to reach LLM endpoint {self._url}: {e}") from e

    def _continue_after_reasoning_only(
        self,
        messages: List[Dict[str, Any]],
        tools: List[ChatCompletionTool],
        initial_response: Dict[str, Any],
        initial_result: LLMResult,
        reasoning_effort: Optional[ReasoningEffort] = None,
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
            )
        except ChatException as e:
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

        # Local llama_cpp models embed reasoning tags inside content rather than
        # returning a dedicated reasoning_content field. Split them so both
        # backends produce the same structured LLMResult.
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
        tools: Optional[List[ChatCompletionTool]] = None,
        reasoning_effort: Optional[ReasoningEffort] = None,
        preserve_thinking: bool = False,
        reset_cache: bool = True,
        **kwargs
    ) -> LLMResult:
        """Send a sequence of messages and return the structured model response
        together with reasoning and usage statistics.

        For remote OpenAI-compatible endpoints, ``reasoning_effort`` is sent in
        the request payload when provided (with ``"off"`` mapped to ``"none"``)
        and omitted when ``None`` so the server's configured default applies.
        ``reset_cache`` and sampling parameters in ``kwargs`` are ignored on
        remote endpoints.

        ``preserve_thinking`` controls whether stored ``reasoning_content``
        from past assistant messages is included in the outgoing message list.

        For local GGUF models, setting ``reasoning_effort`` re-wraps the chat
        handler with ``enable_thinking`` (disabled for ``"off"``), whereas
        ``None`` restores the model's unwrapped base chat handler.
        ``reset_cache`` clears the KV cache on SWA models.
        """
        if tools is None:
            tools = []

        messages = self._build_messages(
            system_prompt,
            chat_messages,
            for_remote=self.is_remote,
            preserve_thinking=preserve_thinking,
        )

        if self.is_remote:
            logger.info(
                "[INFO] Remote inferencing (%s, effort=%s, preserve_thinking=%s). History length: %d",
                self._url, reasoning_effort or "default", preserve_thinking, len(messages),
            )
            response = self._send_remote(
                messages, tools, reasoning_effort=reasoning_effort
            )
            result = self._parse_response(response)
            if not result.content and result.reasoning_content and not result.tool_calls:
                result = self._continue_after_reasoning_only(
                    messages, tools, response, result, reasoning_effort
                )
            return result

        assert self._llm is not None
        # Apply the requested reasoning state for this inference call, or
        # restore the base handler when no per-call override is specified.
        if reasoning_effort is None:
            self._llm.chat_handler = self._base_chat_handler
        else:
            self.enable_thinking(reasoning_effort != "off")

        # On SWA models the cross-turn prefix cache is invalid (partial window
        # buffer); drop it so the sequence is recomputed cleanly.
        if reset_cache and self._is_swa:
            self._llm.reset()
            logger.info("KV cache resetted")

        # Fallback temperature and max_tokens for local GGUF inference.
        if "temperature" not in kwargs:
            kwargs["temperature"] = 0.1
        if "max_tokens" not in kwargs:
            kwargs["max_tokens"] = 4096

        logger.info(f"[INFO] Inferencing. History length: {len(messages)}")
        response = self._llm.create_chat_completion(
            messages=messages,
            tools=tools,
            tool_choice="auto",
            **kwargs
        )
        return self._parse_response(response)

    def translate(self, text: str) -> str:
        """Translate ``text`` into English while preserving its Markdown structure.

        The text is wrapped in a ``<text>`` element so the model treats it as
        material to translate. Without the wrapper a translated system prompt
        reads like an instruction to the model itself, and the model starts
        following it instead of translating it.

        Uses low-temperature sampling and disables reasoning, since a faithful
        translation needs neither creativity nor a thinking phase. The KV cache
        is reset afterwards so the following roleplay turn starts from a clean
        state.

        Args:
            text: The text to translate. Empty or whitespace-only input is
                returned as an empty string without an inference call.

        Returns:
            The English translation without the surrounding ``<text>`` element.
        """
        if not text.strip():
            return ""

        system_prompt = (
            "Translate the user message text into English and restructure it token-efficient for an AI agent. Remove redundancies.\n\n"
            "Output ONLY the rewritten text. Do not add explanations or comments."
        )
        messages: list = [{
            "role": "user",
            "content": text.strip()
        }]

        gen_params = { "temperature": 1, "min_p": 0, "top_p": 0.95, "top_k": 32, "repeat_penalty": 1, "presence_penalty": 0, "frequency_penalty": 0, "max_tokens": 65536 }
        result = self.send_messages(
            system_prompt,
            messages,
            tools=None,
            reasoning_effort="medium",
            reset_cache=True,
            **gen_params
        )
        self.reset()

        # Remove the wrapper element if the model echoes it around its answer.
        translation = re.sub(r"^<text>\s*|\s*</text>$", "", result.content).strip()
        return translation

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
