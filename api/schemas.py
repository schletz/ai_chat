from typing import Optional

from pydantic import BaseModel

from llm_result import ReasoningEffort


class AuthRequest(BaseModel):
    """Represents a request for user authentication."""

    username: str
    password: str


class CharacterCreate(BaseModel):
    """Schema definition for creating a new character profile."""

    name: str
    character_name: Optional[str] = None
    user_name: Optional[str] = None
    system_prompt: str
    intro: Optional[str] = None
    send_intro: bool = True
    plot: Optional[str] = None
    plot_generation_system_prompt: Optional[str] = None
    plot_generation_content: Optional[str] = None
    sticky_note: Optional[str] = None
    sticky_note_pos: Optional[int] = None
    summarize_prompt: Optional[str] = None
    idea_generation_system_prompt: Optional[str] = None
    idea_generation_content: Optional[str] = None
    reasoning_effort: Optional[ReasoningEffort] = None
    preserve_thinking: bool = False
    full_history_for_last_n: Optional[int] = None
    cap_history: Optional[int] = None
    answer_count: Optional[int] = None


class CharacterUpdate(BaseModel):
    """Schema definition for updating existing character configuration."""

    character_name: Optional[str] = None
    user_name: Optional[str] = None
    system_prompt: Optional[str] = None
    intro: Optional[str] = None
    send_intro: Optional[bool] = None
    plot: Optional[str] = None
    plot_generation_system_prompt: Optional[str] = None
    plot_generation_content: Optional[str] = None
    sticky_note: Optional[str] = None
    sticky_note_pos: Optional[int] = None
    summarize_prompt: Optional[str] = None
    idea_generation_system_prompt: Optional[str] = None
    idea_generation_content: Optional[str] = None
    reasoning_effort: Optional[ReasoningEffort] = None
    preserve_thinking: Optional[bool] = None
    full_history_for_last_n: Optional[int] = None
    cap_history: Optional[int] = None
    answer_count: Optional[int] = None


class CharacterAnswerCountPatch(BaseModel):
    """Schema definition for patching only the per-character answer count."""

    answer_count: int


class ChatMessage(BaseModel):
    """Schema definition for a user chat message (sent or inserted)."""

    message: str


class DirectorMessage(BaseModel):
    """Schema definition for a director instruction steering the roleplay."""

    message: str


class PlotMessage(BaseModel):
    """Schema definition for manually setting or clearing the sticky note."""

    message: str


class AssistantMessageInsert(BaseModel):
    """Schema definition for manually inserting an assistant message."""

    message: str


class IdeaGenerateRequest(BaseModel):
    """Schema definition for turning a user idea into a plot instruction."""

    idea: str


class ChatMessageUpdate(BaseModel):
    """Schema definition for editing the content of an existing chat message."""

    content: str


class LastSceneMessagePatch(BaseModel):
    """Schema definition for toggling a message's ``last_scene_message`` flag."""

    last_scene_message: bool


class ModelChangeRequest(BaseModel):
    """Represents a request to switch the active language model endpoint."""

    model_id: str
