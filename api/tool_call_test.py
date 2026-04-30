import logging
import os
import sys

from dotenv import load_dotenv

from character_agent import CharacterAgent
from character_repository import CharacterRepository
from chat_history import ChatHistory
from chat_repository import ChatRepository
from config_manager import ConfigManager
from llm_service import LLMService
from tool_collection import LLMToolCollection

load_dotenv()

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="(%(asctime)s) %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

DATA_DIR = os.getenv("DATA_DIR", "data")
TOOLS_DIR = os.getenv("TOOLS_DIR", "tools")
logger.info(f"Using DATA_DIR: {DATA_DIR}")
logger.info(f"Using TOOLS_DIR: {TOOLS_DIR}")

config_manager = ConfigManager(DATA_DIR)
active_model = config_manager.get_active_model_data()
if not active_model:
    logger.error("No active OpenAI-compatible model endpoint found in system_config.json.")
    sys.exit(1)

llm_service = LLMService(
    url=active_model["url"],
    api_key=active_model.get("api_key"),
    model=active_model.get("model"),
)
character_repo = CharacterRepository(DATA_DIR, "michael")
chat_repo = ChatRepository(DATA_DIR, "michael", "Plot Generator")
chat_repo.delete_all_messages()
chat_history = ChatHistory(character_repo, chat_repo)
llm_tool_collection = LLMToolCollection(TOOLS_DIR, DATA_DIR, config_manager, llm_service)
tools_array = llm_tool_collection.generate_tools_array()
if len(tools_array) == 0:
    logger.warning("No tools were loaded. Ensure that the tools directory contains valid tool modules.")
    sys.exit(1)
logger.info(f"Loaded {len(tools_array)} tools: {tools_array}")

character_agent = CharacterAgent(chat_history, llm_service, llm_tool_collection)
response = character_agent.process_user_message(
    "Dies ist ein Systemtest. Generiere mit dem Tool eine zufällige Zahl und gib sie aus. "
    "Wenn du keine Daten vom Tool bekommen hast, gib einen Fehler aus."
)

logger.info(f"[RESPONSE]\n{response.content}")
