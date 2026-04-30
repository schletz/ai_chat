import time
from typing import Dict, List, Literal, NotRequired, Optional, TypedDict

from repository import Repository


class ChatEntry(TypedDict):
    """A structured dictionary representing a single entry in the chat history."""

    role: Literal["system", "user", "assistant", "tool"]
    timestamp: int
    content: str
    # Extracted reasoning/thinking text for assistant turns, stored separately
    # from the user-facing content so the chat template can replay it to the
    # LLM when preserve_thinking is enabled.
    reasoning_content: NotRequired[str]
    is_agent: Optional[bool]
    # Marks the start of the current scene. When set, the history may be read
    # only from this message onwards (excluding the message itself). Absent
    # unless the user explicitly flagged the message.
    last_scene_message: NotRequired[bool]


class ChatRepository(Repository):
    """Manages chat history state and persistence for a specific user-character pair.

    This class handles loading, saving, and modifying the chat log, which is
    stored as a JSON file. Each instance is scoped to a unique user and character.
    """

    def __init__(self, data_dir: str, user: str, character: str) -> None:
        """Initializes the repository for a specific user and character chat.

        Args:
            data_dir: The base directory where data files are stored.
            user: The username.
            character: The character name.
        """
        super().__init__(
            data_dir,
            f"{self.encode_filename_part(user)}_{self.encode_filename_part(character)}.json",
        )
        self.user = user
        self.character = character

    def get_chat_history(self) -> List[ChatEntry]:
        """Retrieves the entire chat history."""
        return self.data

    def add_assistant_message(
        self,
        content: str,
        tool_calls: Optional[List] = None,
        reasoning_content: Optional[str] = None,
    ) -> int:
        """Appends an assistant's message to the chat history.

        Args:
            content: The user-facing text content of the message.
            tool_calls: An optional list of tool calls made by the assistant.
            reasoning_content: Optional extracted reasoning/thinking text stored
                alongside ``content``.
        """
        history = self.data
        now = int(1000 * time.time())
        msg: Dict = {"timestamp": now, "role": "assistant", "content": content}

        if reasoning_content:
            msg["reasoning_content"] = reasoning_content
        if tool_calls:
            msg["tool_calls"] = tool_calls

        history.append(msg)
        self.data = history
        self.save_changes()
        return now

    def add_user_message(self, content: str) -> int:
        """Appends a user's message to the chat history."""
        return self.__add_chat_entry("user", content)

    def add_tool_message(self, content: str, func_name: str, tool_call_id: str) -> int:
        """Appends a tool's execution result to the chat history."""
        return self.__add_chat_entry("tool", content, func_name, tool_call_id)

    def add_agent_message(self, content: str) -> int:
        """Appends an agent-authored steering message (director/summary) to the history.

        Agent messages are stored with the 'user' role and ``is_agent=True``.
        """
        return self.__add_chat_entry("agent", content)

    def add_director_message(self, content: str) -> int:
        """Inserts an agent message of type director into the history."""
        return self.add_agent_message(f"<director>\n{content}\n</director>")

    def delete_user_message(self, timestamp: int) -> bool:
        """Deletes a user message and any subsequent non-user messages."""
        start_idx = -1
        length = len(self.data)
        for i in range(length - 1, -1, -1):
            message: ChatEntry = self.data[i]
            if message["timestamp"] == timestamp:
                start_idx = i
                break
        if start_idx == -1:
            return False

        next_idx = length
        for i in range(start_idx + 1, length, 1):
            message = self.data[i]
            if message["role"] == "user":
                next_idx = i
                break

        del self.data[start_idx:next_idx]
        self.save_changes()
        return True

    def delete_message(self, timestamp: int) -> bool:
        """Deletes a message identified by its timestamp.

        For genuine user messages (role 'user' with ``is_agent`` False) the
        deletion cascades through any subsequent assistant or tool replies via
        :meth:`delete_user_message`. Every other message is removed on its own.
        """
        for i, message in enumerate(self.data):
            if message.get("timestamp") != timestamp:
                continue
            if message.get("role") == "user" and not message.get("is_agent", False):
                return self.delete_user_message(timestamp)
            del self.data[i]
            self.save_changes()
            return True
        return False

    def update_message_content(self, timestamp: int, content: str) -> bool:
        """Replaces the textual content of an existing message identified by its timestamp."""
        for message in self.data:
            if message.get("timestamp") == timestamp:
                message["content"] = content
                self.save_changes()
                return True
        return False

    def set_last_scene_message(self, timestamp: int, value: bool) -> bool:
        """Sets or clears the ``last_scene_message`` flag of a message."""
        for message in self.data:
            if message.get("timestamp") == timestamp:
                if value:
                    message["last_scene_message"] = True
                else:
                    message.pop("last_scene_message", None)
                self.save_changes()
                return True
        return False

    def delete_last_assistant_message(self) -> bool:
        """Removes the last message if it is an assistant message."""
        last_idx = len(self.data) - 1
        if last_idx < 0:
            return False
        if self.data[last_idx].get("role", "") != "assistant":
            return False
        self.data.pop()
        self.save_changes()
        return True

    def delete_all_messages(self) -> int:
        """Removes every message from the chat history."""
        count = len(self.data)
        if count == 0:
            return 0
        self.data = []
        self.save_changes()
        return count

    def __add_chat_entry(
        self,
        role: str,
        content: str,
        func_name: str = "",
        tool_call_id: str = "",
    ) -> int:
        """Format and append a new entry to the chat history."""
        # A system message resets the history, ensuring it is always the first entry.
        history = self.data if role != "system" else []

        now = int(1000 * time.time())
        if role == "tool":
            history.append(
                {
                    "timestamp": now,
                    "role": "tool",
                    "name": func_name,
                    "content": content,
                    "tool_call_id": tool_call_id,
                }
            )
        elif role == "agent":
            # Agent messages are stored with the 'user' role for model compatibility
            # but are flagged internally to distinguish them from actual user input.
            history.append(
                {"timestamp": now, "role": "user", "content": content, "is_agent": True}
            )
        elif role == "user":
            history.append(
                {"timestamp": now, "role": "user", "content": content, "is_agent": False}
            )
        else:
            history.append(
                {"timestamp": now, "role": role, "content": content, "is_agent": False}
            )

        self.data = history
        self.save_changes()
        return now
