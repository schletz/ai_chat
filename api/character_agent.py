import logging
import re
import threading
import uuid
from typing import Dict, Optional

from chat_exception import ChatException
from chat_history import ChatHistory
from llm_result import LLMResult
from llm_service import LLMService
from tool_collection import LLMToolCollection

logger = logging.getLogger(__name__)


class CharacterAgent:
    """Coordinates LLM inference for a specific character.

    The agent owns everything that requires an inference call (assistant turns,
    plot generation, idea instructions, history summarization) and the ReAct
    tool loop. All history reading and context assembly are delegated to
    :class:`chat_history.ChatHistory`.
    """

    def __init__(
        self,
        chat_history: ChatHistory,
        llm_service: LLMService,
        tool_coll: LLMToolCollection,
    ) -> None:
        self.chat_history = chat_history
        self.character_repo = chat_history.character_repo
        self.chat_repo = chat_history.chat_repo
        self.llm_service = llm_service
        self.character = chat_history.character
        self.tool_collection = tool_coll

    def process_user_message(
        self,
        content: str,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResult:
        """Persists an incoming user message and returns the agent's response."""
        logger.info(f"[USER] {content}")
        self.chat_repo.add_user_message(content)
        return self.__process_history(cancel_event=cancel_event)

    def generate_plot(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        """Generates a director plot and stores it in the character's plot field."""
        intro = self.character_repo.get_intro(self.character)
        intro = re.sub(r"^----*\s*", "", intro, flags=re.MULTILINE)
        system_prompt = self.character_repo.get_plot_generation_system_prompt(self.character)
        content = self.character_repo.get_plot_generation_content(self.character)

        user_messages: list = [
            {
                "role": "user",
                "content": f"# Intro\n\n{intro.strip()}\n\n---\n\n{content.strip()}",
            }
        ]
        llm_result = self.llm_service.send_messages(
            system_prompt.strip(),
            user_messages,
            tools=None,
            reasoning_effort="xhigh",
            cancel_event=cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            raise ChatException("Request cancelled.")
        if llm_result.is_error:
            self.chat_repo.add_assistant_message(llm_result.content)
            return
        # Remove XML elements, if LLM answers with <director>.
        plot = re.sub(r"<[^>]*>", "", llm_result.content, flags=re.DOTALL).strip()
        self.character_repo.set_plot(self.character, plot)

    def summarize(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        """Condenses the current session into a single summary history entry."""
        summarize_prompt = self.character_repo.get_summarize_prompt(self.character)

        chat_context = self.chat_history.get_context(
            include_system_prompt=False,
            include_intro=False,
            include_history=True,
            include_plot=True,
        )

        user_messages: list = [{"role": "user", "content": chat_context}]

        llm_result = self.llm_service.send_messages(
            summarize_prompt,
            user_messages,
            tools=None,
            cancel_event=cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            raise ChatException("Request cancelled.")
        if llm_result.is_error:
            self.chat_repo.add_assistant_message(llm_result.content)
            return llm_result.content
        # Remove XML elements, in case the LLM wrapped its answer in <summary> itself.
        summary = re.sub(r"<[^>]*>", "", llm_result.content, flags=re.DOTALL).strip()

        # Flagging the current last entry as the scene boundary before appending
        # the summary keeps the summary itself inside the new scene, so inference
        # starts exactly at it while the preceding history stays stored.
        stored_history = self.chat_repo.get_chat_history()
        if stored_history:
            self.chat_repo.set_last_scene_message(stored_history[-1]["timestamp"], True)
        self.chat_repo.add_agent_message(f"<summary>\n{summary}\n</summary>")
        return summary

    def request_assistant_message(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResult:
        """Requests one or more assistant turns based on the current chat history."""
        answer_count = self.character_repo.get_answer_count(self.character)
        result = None
        for _ in range(answer_count):
            if cancel_event is not None and cancel_event.is_set():
                raise ChatException("Request cancelled.")
            result = self.__process_history(cancel_event=cancel_event)
            if result.is_error:
                break
        return result

    def generate_idea(
        self,
        idea: str,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResult:
        """Turns a user idea into a plot instruction and stores it as a director message."""
        if not idea:
            idea = "Stay in the scene and deepen it with creative ideas."
        recent_history = self.chat_history.get_context(
            include_system_prompt=False,
            include_intro=True,
            include_plot=False,
            include_history=True,
            history_length=32,
        )
        system_prompt = self.character_repo.get_idea_generation_system_prompt(self.character)
        content = self.character_repo.get_idea_generation_content(self.character)
        user_messages: list = [
            {
                "role": "user",
                "content": f"{recent_history.strip()}\n\n---\n\n{content.strip()}\n\n---\n\n{idea.strip()}",
            }
        ]

        llm_result = self.llm_service.send_messages(
            system_prompt.strip(),
            user_messages,
            tools=None,
            cancel_event=cancel_event,
        )
        if cancel_event is not None and cancel_event.is_set():
            raise ChatException("Request cancelled.")
        if llm_result.is_error:
            self.chat_repo.add_assistant_message(llm_result.content)
            return llm_result
        # Remove XML elements, if the LLM wraps the instruction in tags like <director>.
        instruction = re.sub(r"<[^>]*>", "", llm_result.content, flags=re.DOTALL).strip()
        self.chat_repo.add_director_message(instruction)
        return LLMResult(content=instruction, total_tokens=llm_result.total_tokens)

    def __process_history(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> LLMResult:
        """Executes the core ReAct (Reasoning and Acting) loop."""
        llm_tools = self.tool_collection.generate_tools_array()
        active_system_prompt = self.chat_history.build_system_prompt(
            include_intro=False, include_plot=False
        )
        reasoning_effort = self.character_repo.get_reasoning_effort(self.character)
        preserve_thinking = self.character_repo.get_preserve_thinking(self.character)

        full_history_for_last_n = (
            self.character_repo.get_full_history_for_last_n(self.character) or 0
        )
        cap_history = self.character_repo.get_cap_history(self.character)

        # Assemble context: filter, then compress, then inject.
        history = self.chat_history.get_filtered_chat_history(
            clean_user_messages=False,
            filter_tools=False,
            filter_agent=False,
            cap_history=cap_history,
            current_scene_only=True,
        )

        if full_history_for_last_n > 0:
            history = self.chat_history.get_recent_history(
                history=history, full_history_for_last_n=full_history_for_last_n
            )
        history = self.chat_history.get_injected_chat_history(history)

        llm_result = self.llm_service.send_messages(
            active_system_prompt,
            history,
            llm_tools,
            reasoning_effort=reasoning_effort,
            preserve_thinking=preserve_thinking,
            cancel_event=cancel_event,
        )
        if llm_result.is_error:
            self.chat_repo.add_assistant_message(llm_result.content)
            return llm_result
        if llm_result.reasoning_content:
            logger.info(f"[REASONING]\n{llm_result.reasoning_content}")
        logger.info(f"[ASSIST]\n{llm_result.content}")
        tool_call_info = self.llm_service.get_tool_call(
            llm_result.content, llm_result.tool_calls
        )

        # "Act" part of the ReAct pattern
        while tool_call_info is not None:
            if cancel_event is not None and cancel_event.is_set():
                raise ChatException("Request cancelled.")
            logger.info(f"[TOOL CALL]\n{tool_call_info}")
            call_id = tool_call_info.get("id") or ("call_" + str(uuid.uuid4())[:8])

            tool_calls_array = [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": tool_call_info["func_name"],
                        "arguments": tool_call_info["func_args"] or {},
                    },
                }
            ]

            assistant_content = self.llm_service.strip_tool_call(llm_result.content)

            self.chat_repo.add_assistant_message(
                assistant_content,
                tool_calls=tool_calls_array,
                reasoning_content=llm_result.reasoning_content or None,
            )
            result = self.__handle_tool_call(tool_call_info)
            self.chat_repo.add_tool_message(
                str(result), tool_call_info["func_name"], call_id
            )

            assistant_entry: dict = {
                "role": "assistant",
                "content": assistant_content,
                "tool_calls": tool_calls_array,
            }
            if llm_result.reasoning_content:
                assistant_entry["reasoning_content"] = llm_result.reasoning_content
            history.append(assistant_entry)
            history.append(
                {
                    "role": "tool",
                    "name": tool_call_info["func_name"],
                    "content": str(result),
                    "tool_call_id": call_id,
                }
            )

            llm_result = self.llm_service.send_messages(
                active_system_prompt,
                history,
                llm_tools,
                reasoning_effort=reasoning_effort,
                preserve_thinking=preserve_thinking,
                cancel_event=cancel_event,
            )
            if llm_result.is_error:
                self.chat_repo.add_assistant_message(llm_result.content)
                return llm_result
            if llm_result.reasoning_content:
                logger.info(f"[REASONING]\n{llm_result.reasoning_content}")
            logger.info(f"[ASSIST]\n{llm_result.content}")
            tool_call_info = self.llm_service.get_tool_call(
                llm_result.content, llm_result.tool_calls
            )

        if cancel_event is not None and cancel_event.is_set():
            raise ChatException("Request cancelled.")

        # Remove XML elements, if LLM answers with them.
        clean_response = re.sub(
            r"<[^>]*>[^<]*<[^>]*>", "", llm_result.content, flags=re.DOTALL
        ).strip()
        self.chat_repo.add_assistant_message(
            clean_response,
            reasoning_content=llm_result.reasoning_content or None,
        )

        return LLMResult(
            content=clean_response,
            total_tokens=llm_result.total_tokens,
            reasoning_content=llm_result.reasoning_content,
        )

    def __handle_tool_call(self, tool_call: Dict) -> str:
        """Executes a requested tool and returns its result as a string."""
        func_name = tool_call["func_name"]
        func_args = tool_call["func_args"]
        logger.info(f"-> Executing method '{func_name}' with arguments: {func_args}")

        try:
            result = self.tool_collection.execute_tool(func_name, **func_args)
            logger.info(f"-> Method result: {result}")
        except Exception as e:
            result = f"Error during execution: {str(e)}"
            logger.error(f"-> Error during execution: {str(e)}")

        return str(result)
