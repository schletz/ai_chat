import math
import re
from typing import Optional

import regex

from character_repository import CharacterRepository
from chat_repository import ChatEntry, ChatRepository


# Sentinel timestamp carried by the synthetically injected sticky note entry. It
# never collides with the positive wall-clock timestamps of real messages, so the
# frontend can recognize the sticky note bubble and route its deletion to clearing
# the character's sticky_note instead of deleting a stored message.
INJECTED_STICKY_NOTE_TIMESTAMP = -1


class ChatHistory:
    """Assembles and shapes the conversation context for a specific character.

    This class is the read/assembly layer on top of the persistence repositories.
    It filters and shapes the raw chat history for LLM inference or frontend
    display, injects the character's sticky note, plot and intro into the
    context, and builds the system prompt and inspection context.

    Inferencing itself stays in :class:`character_agent.CharacterAgent`.
    """

    def __init__(
        self,
        character_repo: CharacterRepository,
        chat_repo: ChatRepository,
    ) -> None:
        """Initializes the chat history with its backing repositories.

        Args:
            character_repo: Repository for character data and prompts.
            chat_repo: Repository for the chat log of a specific character.
        """
        self.character_repo = character_repo
        self.chat_repo = chat_repo
        self.character = chat_repo.character
        self.system_prompt = self.character_repo.get_system_prompt(self.character)

    def build_system_prompt(
        self,
        include_intro: bool = False,
        include_plot: bool = False,
    ) -> str:
        """Constructs the full system prompt.

        Args:
            include_intro: Appends the character's intro in an ``<intro>`` block
                when ``send_intro`` is enabled.
            include_plot: Appends the character's stored plot in a ``<plot>``
                block after the intro.

        Returns:
            The complete system prompt string.
        """
        prompt = self.system_prompt

        if include_intro and self.character_repo.get_send_intro(self.character):
            intro = self.character_repo.get_intro(self.character)
            if intro.strip():
                prompt += (
                    "\n\n<intro>\n"
                    + re.sub(r"^----*\s*", "", intro, flags=re.MULTILINE).strip()
                    + "\n</intro>"
                )

        if include_plot:
            plot = self.character_repo.get_plot(self.character).strip()
            if plot:
                prompt += (
                    "\n\n<plot>\n"
                    + re.sub(r"^----*\s*", "", plot, flags=re.MULTILINE)
                    + "\n</plot>"
                )

        return prompt

    def get_filtered_chat_history(
        self,
        clean_user_messages: bool = True,
        filter_tools: bool = True,
        filter_agent: bool = True,
        from_timestamp: int = 0,
        cap_history: int | None = None,
        current_scene_only: bool = False,
    ) -> list[ChatEntry]:
        """Filters and cleans the chat history for frontend display or LLM inference.

        This performs only filtering and cleaning; it never injects synthetic
        entries. Use :meth:`get_injected_chat_history` afterwards (typically once
        the history has been compressed) to add the sticky note, plot and intro.
        """
        if cap_history == 0:
            return []
        raw_history = self.chat_repo.get_chat_history()
        tag_pattern = re.compile(r"<[^>]+>.*<[^>]+>", flags=re.DOTALL)
        strip_xml_pattern = re.compile(r"<[^>]*>[^<]*<[^>]*>", flags=re.DOTALL)

        def clean_entry(msg: ChatEntry) -> Optional[ChatEntry]:
            if msg.get("timestamp", 0) <= from_timestamp:
                return None

            role = msg["role"]
            is_agent = msg.get("is_agent", False)
            if filter_tools and role == "assistant" and "tool_calls" in msg:
                return None
            if filter_tools and role == "tool":
                return None
            if filter_agent and is_agent is True:
                return None

            raw_content = msg["content"]

            if role == "assistant":
                if "tool_calls" in msg:
                    clean_content = raw_content
                else:
                    clean_content = strip_xml_pattern.sub("", raw_content).strip()
            elif role == "user" and not is_agent:
                clean_content = (
                    tag_pattern.sub("", raw_content).strip()
                    if clean_user_messages
                    else raw_content
                )
            else:
                clean_content = raw_content

            if len(clean_content) == 0 and not msg.get("tool_calls"):
                return None

            clean_msg = msg.copy()
            clean_msg["content"] = clean_content
            return clean_msg

        clean_history: list[ChatEntry] = []
        if cap_history is None and not current_scene_only:
            for msg in raw_history:
                cleaned = clean_entry(msg)
                if cleaned is not None:
                    clean_history.append(cleaned)
        else:
            # Walk backwards and stop as soon as enough entries are collected.
            for msg in reversed(raw_history):
                if current_scene_only and msg.get("last_scene_message", False):
                    break
                cleaned = clean_entry(msg)
                if cleaned is not None:
                    clean_history.append(cleaned)
                    if cap_history is not None and len(clean_history) >= cap_history:
                        break
            clean_history.reverse()

        return clean_history

    def get_injected_chat_history(self, history: list[ChatEntry]) -> list[ChatEntry]:
        """Adds synthetic context entries (sticky note, plot, intro) to a filtered history.

        The passed list is mutated in place and returned for convenience.
        """
        self.__inject_sticky_note(history)
        self.__inject_plot(history)
        self.__inject_intro(history)
        return history

    def __inject_sticky_note(self, clean_history: list[ChatEntry]) -> None:
        """Inserts the character's sticky note at its configured position."""
        sticky_note = self.character_repo.get_sticky_note(self.character)
        if not sticky_note:
            return

        pos = self.character_repo.get_sticky_note_pos(self.character)
        if pos <= 0:
            insert_idx = len(clean_history)
        else:
            insert_idx = 0
            user_count = 0
            for i in range(len(clean_history) - 1, -1, -1):
                if clean_history[i]["role"] == "user":
                    user_count += 1
                    if user_count == pos:
                        insert_idx = i
                        break

        sticky_note_entry: ChatEntry = {
            "timestamp": INJECTED_STICKY_NOTE_TIMESTAMP,
            "role": "user",
            "content": f"<plot>\n{sticky_note}\n</plot>",
            "is_agent": True,
        }
        clean_history.insert(insert_idx, sticky_note_entry)

    def __inject_intro(self, clean_history: list[ChatEntry]) -> None:
        """Prepends the character's intro wrapped in ``<intro>`` when ``send_intro`` is enabled."""
        if not self.character_repo.get_send_intro(self.character):
            return
        intro = self.character_repo.get_intro(self.character)
        if intro:
            content = (
                "<intro>\n"
                + re.sub(r"^----*\s*", "", intro, flags=re.MULTILINE).strip()
                + "\n</intro>\n"
            )
            clean_history.insert(
                0, {"role": "user", "timestamp": 0, "content": content, "is_agent": True}
            )

    def __inject_plot(self, clean_history: list[ChatEntry]) -> None:
        """Prepends the character's stored plot wrapped in ``<plot>`` when present."""
        plot = self.character_repo.get_plot(self.character).strip()
        if plot:
            content = (
                "<plot>\n"
                + re.sub(r"^----*\s*", "", plot, flags=re.MULTILINE)
                + "\n</plot>\n"
            )
            clean_history.insert(
                0, {"role": "user", "timestamp": 0, "content": content, "is_agent": True}
            )

    def get_recent_history(
        self, history: list[ChatEntry], full_history_for_last_n: int = 32
    ) -> list[ChatEntry]:
        """Samples the history with exponential thinning beyond the last N entries."""
        if full_history_for_last_n <= 0:
            return []

        factor = math.exp(math.log(2) / full_history_for_last_n)
        distance = 1.0

        i = len(history) - 1
        recent_history = []
        while i >= 0:
            recent_history.append(history[i])
            i -= int(distance)
            distance *= factor
        recent_history.reverse()
        return recent_history

    def get_history_text(
        self,
        history: list[ChatEntry],
        full_history_for_last_n: int = 32,
        user_name: str = "USER",
        character_name: str = "ASSISTANT",
    ) -> str:
        """Creates a rolling text summary using exponential distance thinning."""
        clean_regex = regex.compile(r"[^\p{L}\p{N}\p{P}\p{Z}\p{Sm}]+")
        whitespace_regex = regex.compile(r"[\n\t ]+")

        factor = round(math.exp(math.log(2) / full_history_for_last_n) * 4194304) / 4194304
        distance = 1.0
        i = len(history) - 1

        summary_str = ""
        while i >= 0:
            message = history[i]
            role = f"{user_name.upper()}" if message["role"] == "user" else f"{character_name.upper()}"
            content = whitespace_regex.sub(" ", message["content"])
            content = clean_regex.sub("", content)
            summary_str = f"[{role}] {content}\n{summary_str}"
            i -= int(distance)
            distance *= factor

        return summary_str

    def get_history(
        self,
        fromTimestamp: int = 0,
        debug: bool = False,
    ) -> list[ChatEntry]:
        """Returns the chat history for frontend display."""
        if debug:
            history = self.get_filtered_chat_history(
                False, False, False, from_timestamp=fromTimestamp,
            )
        else:
            history = self.get_filtered_chat_history(
                from_timestamp=fromTimestamp, filter_agent=False,
            )
            # Omit hidden reasoning from the regular UI payload; debug mode keeps it.
            for entry in history:
                entry.pop("reasoning_content", None)
        return self.get_injected_chat_history(history)

    def get_context(
        self,
        include_system_prompt: bool = True,
        include_intro: bool = True,
        include_history: bool = True,
        include_plot: bool = False,
        history_length: Optional[int] = None,
    ) -> str:
        """Builds the markdown-formatted session context for inspection, summary, and idea generation."""
        intro = self.character_repo.get_intro(self.character) if include_intro else ""
        plot = (
            self.character_repo.get_plot(self.character)
            or self.character_repo.get_sticky_note(self.character)
            if include_plot
            else ""
        )
        context_str = ""
        separator = "\n\n---\n\n"

        if include_system_prompt:
            active_system_prompt = self.build_system_prompt()
            context_str += (
                f"{(separator if context_str else '')}# System Prompt\n\n"
                f"{re.sub(r'^----*\s*', '', active_system_prompt, flags=re.MULTILINE)}"
            )
        if intro:
            context_str += (
                f"{(separator if context_str else '')}# Intro\n\n"
                f"{re.sub(r'^----*\s*', '', intro, flags=re.MULTILINE)}"
            )
        if plot:
            context_str += (
                f"{(separator if context_str else '')}# Plot\n\n"
                f"{re.sub(r'^----*\s*', '', plot, flags=re.MULTILINE)}"
            )

        if include_history:
            history = self.get_filtered_chat_history(
                clean_user_messages=True,
                filter_tools=True,
                filter_agent=True,
                cap_history=history_length,
            )
            full_history_for_last_n = (
                self.character_repo.get_full_history_for_last_n(self.character) or 256
            )

            user_name = self.character_repo.get_user_name(self.character)
            character_name = self.character_repo.get_character_name(self.character)
            history_text = self.get_history_text(
                history,
                full_history_for_last_n=full_history_for_last_n,
                user_name=user_name,
                character_name=character_name,
            )
            context_str += f"{(separator if context_str else '')}# Chat History\n\n{history_text}"

        return context_str.strip()
