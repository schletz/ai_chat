# AI Chat — Agent Reference

Scope: Full repository (`api/` FastAPI backend, `frontend/` Vue 3 + TypeScript SPA, `docs/index.html` single-file build, `.githooks/`).
Conventions: Paths are relative to the repository root unless absolute Windows paths are given for external contracts. Timestamps are Unix epoch milliseconds (wall-clock UTC). UI copy is German; code and this reference are English.
Read the diagrams first.

## Purpose

- Multi-user roleplay and chat web application backed by OpenAI-compatible Chat Completions endpoints (primarily a local `llama-server`).
- Per-character prompt and narrative scaffolding: system prompt, toggleable `<intro>` block, generated `<plot>`, positioned sticky note, director instructions, scene boundaries, session summarization, and exponential history thinning.
- ReAct tool-calling loop with dynamically loaded Python tool plugins (`BaseTool` + `@llm_tool`).
- Single-file Vue 3 SPA built into `docs/index.html` for GitHub Pages or local hosting, authenticating via `HttpOnly` JWT cookies with automatic token refresh and self-signed HTTPS certificate acceptance.
- Immediate HTTP-disconnect cancellation that aborts upstream `llama-server` generation.

## Diagrams

Legend:
- **Component diagram:** solid arrows = data flow (writer -> file -> reader); dashed arrows = runtime call / HTTP request.
- **Class diagram:** solid arrow = holds instance; dashed arrow = creates, calls, or injects; hollow triangle = inherits.
- **Pure constants / small schema modules** not drawn: `api/schemas.py` (Pydantic request DTOs), `api/llm_result.py` (`LLMResult`, `ReasoningEffort`, `ToolDefinition`), `api/chat_exception.py` (`ChatException`), `api/win_asyncio_patch.py` (`silence_proactor_connection_reset`).

### System Overview

![For human readers only; the PlantUML source below holds the same content](diagrams/system_overview.svg)

```plantuml
@startuml system_overview
title System Overview and External Contracts

component "Vue 3 SPA\n(docs/index.html)" as spa
component "FastAPI API\n(api/api.py)" as api
component "Offline Plot Harness\n(F:\\ai_chat_data\\plots\\inference_test)" as harness

folder "DATA_DIR (F:\\ai_chat_data)" as data_dir {
  artifact "system_config.json" as sys_cfg
  artifact "users.json" as users_json
  artifact "<b64_user>_characters.json" as chars_json
  artifact "<b64_user>_<b64_char>.json" as chat_json
}

folder "TOOLS_DIR (*.py)" as tools_dir

node "llama-server\n(C:\\llama-server, :9931)" as llama
cloud "External OpenAI API\n(e.g. Venice AI)" as ext_api

spa ..> api : HTTPS REST + JWT cookies
api ..> llama : HTTP POST /v1/chat/completions
api ..> ext_api : HTTPS POST + Bearer key
harness ..> llama : HTTP POST /v1/chat/completions

api <--> sys_cfg : active_model_id / endpoints
api <--> users_json : PBKDF2 auth
api <--> chars_json : character profiles
api <--> chat_json : chat history JSON
tools_dir --> api : dynamic plugin import
@enduml
```

### Backend Architecture

![For human readers only; the PlantUML source below holds the same content](diagrams/backend_architecture.svg)

```plantuml
@startuml backend_architecture
title Backend Modules and Dependency Graph

package "HTTP Layer (api/routers)" {
  class auth <<module>> {
    JWT cookie auth, refresh, logout
    and self-signed cert redirect
  }
  class characters <<module>> {
    CRUD and answer_count patch
    for user characters
  }
  class chat <<module>> {
    History, context, inference
    and disconnect-aware abort
  }
  class system <<module>> {
    Lists and switches active
    OpenAI endpoint ID
  }
}

class dependencies <<module>> {
  Scoped per-request FastAPI DI
  and JWT cookie verification
}

package "Domain & Inference (api)" {
  class CharacterAgent {
    Owns inference turns, plot/idea/summary
    generation and ReAct tool loop
  }
  class ChatHistory {
    Filters history, thins older turns
    and injects sticky note, plot, intro
  }
  class LLMService {
    OpenAI Chat Completions HTTP client
    with async task abort and continuation
  }
  class LLMToolCollection {
    Scans TOOLS_DIR via reflection and
    executes @llm_tool methods
  }
  class BaseTool {
    Base class for plugins with
    data_dir, config and llm access
  }
}

package "Persistence (api)" {
  class Repository {
    Base JSON file reader/writer
    and base64url filename encoder
  }
  class UserRepository {
    PBKDF2-HMAC-SHA256 user store
    and constant-time auth check
  }
  class CharacterRepository {
    Per-user character settings,
    prompt defaults and migrations
  }
  class ChatRepository {
    Per-character chat log persistence
    and scene-boundary flags
  }
  class ConfigManager {
    Reads/writes system_config.json
    and filters valid URL endpoints
  }
}

auth ..> dependencies
characters ..> dependencies
chat ..> dependencies
system ..> dependencies

dependencies ..> UserRepository
dependencies ..> CharacterRepository
dependencies ..> ChatRepository
dependencies ..> ChatHistory
dependencies ..> CharacterAgent
dependencies ..> LLMService
dependencies ..> LLMToolCollection
dependencies ..> ConfigManager

CharacterAgent --> ChatHistory
CharacterAgent --> LLMService
CharacterAgent --> LLMToolCollection
ChatHistory --> CharacterRepository
ChatHistory --> ChatRepository
LLMToolCollection --> BaseTool
LLMToolCollection --> LLMService
LLMToolCollection --> ConfigManager

UserRepository --|> Repository
CharacterRepository --|> Repository
ChatRepository --|> Repository
@enduml
```

### Inference and Cancellation Flow

![For human readers only; the PlantUML source below holds the same content](diagrams/inference_flow.svg)

```plantuml
@startuml inference_flow
title Chat Inference, Context Assembly, and Abort Flow

start
:POST /characters/{name}/chat or /chat/assistant;
:Acquire app-wide asyncio llm_lock;
note right
  Serializes calls for single-slot
  llama-server (-np 1)
end note

fork
  :Poll request.is_disconnected every 0.2s;
  if (Client aborted HTTP?) then (yes)
    :Set cancel_event & call
    llm_service.abort_active_request;
    :Cancel AsyncClient task on worker loop
    -> TCP socket closed -> llama-server aborts;
  endif
fork again
  :ChatHistory.get_filtered_chat_history
  (current_scene_only=True, cap_history);
  if (full_history_for_last_n > 0?) then (yes)
    :ChatHistory.get_recent_history
    (exponential thinning);
  endif
  :ChatHistory.get_injected_chat_history;
  note right
    Order of insertion:
    1. sticky_note at sticky_note_pos
    2. prepend <plot> at index 0
    3. prepend <intro> at index 0 if send_intro
  end note
  :LLMService.send_messages
  (POST /v1/chat/completions via AsyncClient);
  if (Empty content & reasoning_content & no tool_calls?) then (yes)
    :Continuation POST with
    continue_final_message="content";
  endif
  while (tool_call detected?) is (yes)
    :Persist assistant tool_calls + reasoning_content;
    :Execute plugin via LLMToolCollection;
    :Persist tool result & append to working history;
    :LLMService.send_messages (next ReAct step);
  endwhile (no)
  :Strip XML tags from content;
  :Persist assistant message + reasoning_content;
end fork

:Release llm_lock & return role, content, total_tokens;
stop
@enduml
```

### Frontend Architecture

![For human readers only; the PlantUML source below holds the same content](diagrams/frontend_architecture.svg)

```plantuml
@startuml frontend_architecture
title Frontend Views, Components, and Services

class router <<module>> {
  Hash router with one-time
  session auth guard
}

package "Views (frontend/src/views)" {
  class LoginView <<view>> {
    Username/password login and
    self-signed cert redirect flow
  }
  class CharacterListView <<view>> {
    Lists user characters with
    logout and settings links
  }
  class ChatView <<view>> {
    Main chat UI, message actions,
    AbortController cancel, context panel
  }
  class CharacterFormView <<view>> {
    Create/edit character prompts,
    send_intro, history limits, effort
  }
  class SettingsView <<view>> {
    Configures localStorage api_url
    and switches active server model
  }
}

package "Components (frontend/src/components)" {
  class ChatHeader <<component>> {
    Character title, token badge
    and burger menu toggle
  }
  class ChatMenu <<component>> {
    Answer count, debug, plot/summary
    triggers, context, clear, settings
  }
  class ChatMessageBubble <<component>> {
    Markdown-lite bubble, inline edit,
    delete and scene-boundary menu
  }
  class AgentMessageBubble <<component>> {
    Collapsible steering bubble for
    director, summary, plot, intro
  }
  class ContextPanel <<component>> {
    Fetches /chat/context and
    renders in TextViewerPanel
  }
  class TextViewerPanel <<component>> {
    Fullscreen read-only textarea
    with clipboard copy button
  }
  class AsyncButton <<component>> {
    Button with loading spinner
    and error alert handling
  }
  class CancellableButton <<component>> {
    Provides AbortSignal to action
    and aborts on second click
  }
}

package "Services (frontend/src/services)" {
  class api <<module>> {
    Axios client with cookie creds
    and 401 refresh-token queue
  }
  class LoginService <<service>> {
    Auth login/logout and
    localStorage username state
  }
  class CharacterListService <<service>> {
    Fetches character list and
    exports Character DTO types
  }
  class CharacterFormService <<service>> {
    Character CRUD and
    answer_count PATCH helper
  }
  class ChatService <<service>> {
    All /chat endpoints with
    optional AbortSignal forwarding
  }
  class SystemService <<service>> {
    GET /system/models and
    POST /system/model wrapper
  }
}

router ..> LoginView
router ..> CharacterListView
router ..> ChatView
router ..> CharacterFormView
router ..> SettingsView
router ..> api

LoginView ..> LoginService
LoginView ..> AsyncButton
CharacterListView ..> CharacterListService
CharacterListView ..> LoginService
SettingsView ..> SystemService
SettingsView ..> AsyncButton
CharacterFormView ..> CharacterFormService
CharacterFormView ..> AsyncButton

ChatView --> ChatHeader
ChatView --> ContextPanel
ChatView --> ChatMessageBubble
ChatView --> AgentMessageBubble
ChatView --> AsyncButton
ChatView --> CancellableButton
ChatView ..> ChatService
ChatView ..> CharacterFormService

ChatHeader --> ChatMenu
ContextPanel --> TextViewerPanel
ContextPanel ..> ChatService

ChatMenu -[hidden]-> ChatService

LoginService ..> api
CharacterListService ..> api
CharacterFormService ..> api
ChatService ..> api
SystemService ..> api
@enduml
```

## Contracts and File Formats

### External Ecosystem & `llama-server` Contracts

All inference is delegated over HTTP(S) to an OpenAI-compatible `/v1/chat/completions` server. The local deployment uses these external locations (per user):

| Component | Path / Endpoint | Role & Contract |
| --- | --- | --- |
| Local `llama-server` deployment | `C:\llama-server\` | Runs `llama-server.exe` on `http://localhost:9931/v1/chat/completions` (`startServerGlimmerQ8_DFlash_cvec.cmd` for text chat, `-np 1`, `-c 102400`, DFlash-2 speculative draft, `--cvec-mode project` refusal-direction vector). |
| `llama.cpp` source repo | `C:\Github\llama.cpp\` | Custom CUDA 13.5 / Blackwell (`120a-real`) build with local `--cvec-mode project` patch; binaries copied from `build-cuda\bin\` to `C:\llama-server\`. |
| Original BF16 model weights | `C:\Users\Michael\Downloads\Muse-Glimmer-1.5-30B\` | Source weights converted/quantized into local GGUFs. |
| Active quantized GGUF models | `C:\Users\Michael\.lmstudio\models\meta-models\Muse-Glimmer-1.5-30B-GGUF\` | Holds `Muse-Glimmer-1.5-30B-Q6_K-Q8_0.gguf`, DFlash draft `dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf`, and `Muse-Glimmer-1.5-30B-refusal-direction.gguf`. |
| Offline plot test harness | `F:\ai_chat_data\plots\` (`inference_test\play.py`) | Mirrors this app's exact message sequence (`system`, `<intro>`, `<plot>`, optional `<summary>`, alternating turns without `reasoning_content`) against `http://localhost:9931/v1/chat/completions`. |

Protocol contracts with `llama-server`:
- **Server-owned sampling:** Requests intentionally omit `temperature`, `min_p`, `top_p`, `top_k`, `repeat_penalty`, `frequency_penalty`, `presence_penalty`, and `max_tokens`. The server startup script owns all sampling defaults (currently `temperature=1`, `top_p=0.95`, `top_k=32`, `min_p=0`, `--reasoning-effort high`).
- **Reasoning effort mapping:** `reasoning_effort` is omitted when `None` (server default applies). When set, `"off"` is mapped to OpenAI `"none"`; `"low"`, `"medium"`, `"high"`, and `"xhigh"` pass through unchanged. Note: Muse Glimmer's template maps `low/medium/high/xhigh` to `8/32/256/512` and does not disable reasoning on `"none"`.
- **Reasoning-only continuation:** Muse Glimmer occasionally emits `<|eot|>` inside `to=self` leaving `content` empty. `LLMService._continue_after_reasoning_only` strips trailing `<|eot|>`/`<|eom|>` from `reasoning_content` and issues one follow-up POST with `add_generation_prompt: false` and `continue_final_message: "content"`.
- **Single-slot serialization & abort:** `llama-server` runs with `-np 1`. The API serializes inference with an app-wide `asyncio.Lock` (`llm_lock`). Closing the upstream TCP socket (by cancelling the `httpx.AsyncClient` task on client disconnect) aborts `llama-server` slot generation immediately.

### Data Directory Layout (`DATA_DIR`)

Default `DATA_DIR` is `api/data`; production `.env` points to `F:\ai_chat_data`. Filenames containing user or character names are URL-safe base64 without `=` padding (`Repository.encode_filename_part`).

| File / Folder | Writer | Contents |
| --- | --- | --- |
| `system_config.json` | `ConfigManager`, `POST /system/model` | Active model ID and list of OpenAI endpoints. Legacy entries lacking `url` are ignored on read. |
| `users.json` | `api/create_user.py` (`UserRepository`) | Array of `{username, salt, hash}` (PBKDF2-HMAC-SHA256, 100k iterations, 16-byte random salt). |
| `<b64_user>_characters.json` | `CharacterRepository` | Array of `CharacterEntry` objects for one user. |
| `<b64_user>_<b64_char>.json` | `ChatRepository` | Chronological array of `ChatEntry` objects for one user-character pair. |
| `TOOLS_DIR/*.py` | Developer | Python modules subclassing `BaseTool` with `@llm_tool`-decorated methods. |
| `docs/index.html` | `vite build` (`.githooks/pre-commit`) | Self-contained single-file production SPA (`vite-plugin-singlefile`). **`emptyOutDir: true` wipes `docs/` on every build.** |
| `diagrams/*.svg` | `document-software` renderer | Rendered SVG counterparts of the PlantUML blocks in `REFERENCE.md`. Kept outside `docs/` so frontend builds do not erase them. |

### JSON File Formats

`system_config.json`:
```json
{
  "active_model_id": "llama-server",
  "models": [
    { "id": "llama-server", "url": "http://localhost:9931/v1/chat/completions" },
    { "id": "remote", "url": "https://api.example/v1/chat/completions", "model": "model-id", "api_key": "..." }
  ]
}
```

`<b64_user>_characters.json` (single item):
```json
{
  "name": "Schulguide",
  "character_name": "Lisa",
  "user_name": "Paul",
  "system_prompt": "...",
  "intro": "...",
  "send_intro": true,
  "plot": "...",
  "sticky_note": "...",
  "sticky_note_pos": 0,
  "plot_generation_system_prompt": "...",
  "plot_generation_content": "...",
  "summarize_prompt": "...",
  "idea_generation_system_prompt": "...",
  "idea_generation_content": "...",
  "reasoning_effort": "high",
  "preserve_thinking": false,
  "full_history_for_last_n": 32,
  "cap_history": 100,
  "answer_count": 1
}
```

`<b64_user>_<b64_char>.json` (single item):
```json
{
  "timestamp": 1766950000000,
  "role": "assistant",
  "content": "Hallo!",
  "reasoning_content": "...",
  "tool_calls": [{"id": "call_1234", "type": "function", "function": {"name": "fn", "arguments": {}}}],
  "is_agent": false,
  "last_scene_message": true
}
```
Tool results use `{"timestamp", "role": "tool", "name", "content", "tool_call_id"}`. Agent steering entries (`<director>`, `<summary>`) are stored with `"role": "user", "is_agent": true`.

### Environment Configuration (`api/.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | *(required)* | HMAC-SHA256 signing key for JWT access/refresh cookies; startup raises `ValueError` if missing. |
| `CORS_ORIGINS` | `""` | Comma-separated allowed browser origins (CORS uses `allow_credentials=True` and `allow_private_network=True` for public HTTPS origins calling `localhost`). |
| `DATA_DIR` | `"data"` | Directory containing `system_config.json`, `users.json`, and character/chat JSON files. |
| `TOOLS_DIR` | `"tools"` | Directory scanned for `BaseTool` plugin modules. |
| `HOST` / `PORT` | `"0.0.0.0"` / `8000` | Uvicorn bind address and port. |
| `SSL_KEYFILE` / `SSL_CERTFILE` | `"key.pem"` / `"cert.pem"` | TLS key and certificate for HTTPS (required for `Secure; SameSite=None` cross-origin cookies). |

### HTTP API Contract

All `/characters/*` routes require a valid `access_token` `HttpOnly` cookie (HS256 JWT, 1 h lifetime; `refresh_token` lasts 7 d and rotates both cookies). `/system/*` and `/users/*` do not check `access_token`.

| Method & Path | Body / Query | Response / Side Effect |
| --- | --- | --- |
| `GET /accept-cert` | `?redirectUrl=...` | 302 redirect appending `certificateAccepted=true` after user trusts self-signed cert. |
| `POST /users/auth` | `{username, password}` | Sets `access_token` & `refresh_token` cookies (`Secure`, `HttpOnly`, `SameSite=none`). |
| `POST /users/refresh` | `refresh_token` cookie | Rotates both cookies; 401 if missing/invalid. |
| `POST /users/logout` | — | Deletes both JWT cookies. |
| `GET /system/models` | — | `{active_model_id, models}` (filtered to entries with `url`). |
| `POST /system/model` | `{model_id}` | Updates `active_model_id` in `system_config.json`; takes effect on next request. |
| `GET /characters` | — | `{characters: CharacterEntry[]}` for authenticated user. |
| `POST /characters` | `CharacterCreate` | 201; creates character (400 if duplicate name). |
| `PUT /characters/{name}` | `CharacterUpdate` | Updates provided fields (`exclude_unset=True`); empty strings clear optional text fields. |
| `PATCH /characters/{name}/answer-count` | `{answer_count}` | Updates only `answer_count`. |
| `DELETE /characters/{name}` | — | Removes character profile and deletes its chat JSON file. |
| `GET /characters/{name}/chat` | `?fromTimestamp=0&debug=false` | Filtered history plus injected `<intro>` (if `send_intro`), `<plot>`, and sticky note (`timestamp=-1`). |
| `GET /characters/{name}/chat/context` | — | `{context}` Markdown text combining system prompt, intro, plot/sticky note, and thinned history. |
| `POST /characters/{name}/chat` | `{message}` | Persists user message, runs cancellable ReAct inference, returns `{role, content, total_tokens}`. |
| `POST /characters/{name}/chat/assistant` | — | Runs `answer_count` cancellable inference turns on existing history; returns last `{role, content, total_tokens}`. |
| `POST /characters/{name}/chat/director` | `{message}` | Appends `<director>` agent message without inference. |
| `POST /characters/{name}/chat/plot/insert` | `{message}` | Sets `sticky_note` (empty string clears it) without inference. |
| `POST /characters/{name}/chat/plot/generate` | — | Runs cancellable `xhigh`-effort plot generation from intro and overwrites `plot`. |
| `POST /characters/{name}/chat/summary/generate` | — | Runs cancellable summary, marks prior last entry `last_scene_message=true`, appends `<summary>` entry, returns `{message, summary}`. |
| `POST /characters/{name}/chat/idea/generate` | `{idea}` | Runs cancellable idea generation using recent 32 messages + intro, appends `<director>` entry, returns `{message, idea, is_error}`. |
| `POST /characters/{name}/chat/assistant/insert` | `{message}` | Appends assistant message without inference. |
| `POST /characters/{name}/chat/user/insert` | `{message}` | Appends user message without inference. |
| `PATCH /characters/{name}/chat/{timestamp}` | `{content}` | Edits message content by wall-clock timestamp. |
| `PATCH /characters/{name}/chat/{timestamp}/scene` | `{last_scene_message}` | Sets or clears scene boundary flag. |
| `DELETE /characters/{name}/chat/messages` | — | Clears entire chat history; returns `{message, deleted}`. |
| `DELETE /characters/{name}/chat/{timestamp}` | — | Deletes single message, or cascades through following non-user replies if target is a non-agent user message. |

## Command Line & Dependencies

### Entry Points

- **Run API server:** `cd api && python api.py` (or `api/start_server.cmd`, which auto-restarts on exit and redirects stderr to `api/error.log`).
- **Create user:** `cd api && python create_user.py <username> <password>`.
- **Generate local TLS cert:** `cd api && python create_cert.py` (writes `key.pem` and `cert.pem` in CWD).
- **Tool-calling smoke test:** `cd api && python tool_call_test.py` (tests active endpoint against user `michael`, character `Plot Generator`).
- **Frontend dev server:** `cd frontend && npm run dev` (binds `0.0.0.0:5173`).
- **Frontend production build:** `cd frontend && npm run build` (runs `vue-tsc --noEmit && vite build`, writes `docs/index.html`).
- **Install pre-commit hook:** `install-hooks.cmd` / `install-hooks.sh` (sets `git config core.hooksPath .githooks`; `.githooks/pre-commit` rebuilds and stages `docs/` on every commit).

### Dependencies

- **Backend (Python 3.14):** `fastapi`, `uvicorn`, `pydantic`, `httpx`, `PyJWT`, `python-dotenv`, `cryptography`, `PyYAML`, `regex`. No `llama-cpp-python` dependency.
- **Frontend (Node.js):** `vue` (`^3.5.48`), `vue-router` (`^5.7.7`), `axios` (`^1.23.0`); dev: `vite` (`^8.4.6`), `@vitejs/plugin-vue` (`^6.1.2`), `vite-plugin-singlefile` (`^2.3.4`), `vue-tsc` (`^3.4.5`), `typescript` (`^6.0.3` — pinned to TS 6 because `vue-tsc` / `@volar/typescript` relies on the classic TypeScript JS API).

## API

### Backend Core & Services

#### `api.py` & `dependencies.py`

`lifespan` only populates immutable settings (`data_dir`, `tools_dir`, `secret_key`, `algorithm`) and the app-wide `llm_lock` on `app.state`. `ConfigManager`, `LLMService`, and `LLMToolCollection` are scoped per-request dependencies (`use_cache=True`), so route handlers, `CharacterAgent`, and `LLMToolCollection` share the exact same `LLMService` instance within one request, and edits to `system_config.json` take effect immediately without restarting. `silence_proactor_connection_reset()` runs at import time to mute benign Windows `WinError 10054` socket-reset noise.

| Symbol | Summary |
| --- | --- |
| `get_llm_service(config_manager)` | Instantiates scoped `LLMService` for active endpoint; raises HTTP 503 if no valid URL endpoint is active. |
| `get_tool_collection(tools_dir, data_dir, config_manager, llm_service)` | Instantiates scoped `LLMToolCollection` bound to the request's `LLMService`. |
| `get_current_user(request, secret_key, algorithm)` | Validates `access_token` cookie; raises HTTP 401 on missing/invalid/expired JWT. |
| `get_chat_history` / `get_character_agent` | Composes per-request repositories, `ChatHistory`, `LLMService`, and `LLMToolCollection`. |

#### `LLMService` (`api/llm_service.py`)

Synchronous facade over an internal per-call `httpx.AsyncClient` executed via `asyncio.run`. Running an async client inside the worker thread lets `abort_active_request()` cancel the active asyncio task via `loop.call_soon_threadsafe(task.cancel)`, immediately closing the TCP socket to `llama-server` (whereas `httpx.Client.close()` blocks on `httpcore`'s connection lock).

| Field | Meaning |
| --- | --- |
| `_OPENAI_REASONING_EFFORT` | Maps `"off" -> "none"`, keeping `"low"`, `"medium"`, `"high"`, `"xhigh"` verbatim. |
| `_GEMMA_THOUGHT_PATTERN`, `_THINK_TAG_PATTERN` | Fallback regexes splitting embedded reasoning blocks when an endpoint omits `reasoning_content`. |
| `_TRAILING_REASONING_STOP_TOKEN` | Strips leaked trailing `<|eot|>` / `<|eom|>` tokens from `reasoning_content`. |
| `_timeout = 600.0` | HTTP read/connect timeout in seconds. |

| Method | Summary |
| --- | --- |
| `send_messages(system_prompt, chat_messages, tools, reasoning_effort, preserve_thinking, cancel_event) -> LLMResult` | Builds OpenAI messages, POSTs completion, parses reasoning/tool calls, triggers continuation if content is empty with non-empty reasoning, and converts upstream HTTP 500 errors (e.g. `llama-server` PEG parser failures) into `LLMResult(is_error=True)`. |
| `abort_active_request() -> None` | Thread-safely cancels the active `_do_post` asyncio task to sever the TCP connection immediately. |
| `_build_messages(system_prompt, chat_messages, preserve_thinking)` | Serializes dict `tool_calls` arguments to JSON strings; omits past `reasoning_content` when `preserve_thinking=False` except during an active tool-call turn (history ends with `role == "tool"`). |
| `_continue_after_reasoning_only(...) -> LLMResult` | Re-sends prefilled `reasoning_content` with `add_generation_prompt=False` and `continue_final_message="content"`; falls back to initial result on endpoint error unless cancelled. |
| `get_tool_call(content, tool_calls) -> Dict \| None` | Extracts the first structured OpenAI tool call, falling back to Gemma `<|tool_call>call:name{...}<tool_call|>` markup parsed via YAML. |
| `strip_tool_call(content) -> str` | Removes raw `<|tool_call>...<tool_call|>` markup so tool calls are not duplicated alongside structured `tool_calls`. |

#### `CharacterAgent` (`api/character_agent.py`)

Owns every operation that invokes the LLM. Every inference method accepts `cancel_event: Optional[threading.Event]` and checks it before persisting results or looping so cancelled calls never write partial output.

| Method | Summary |
| --- | --- |
| `process_user_message(content, cancel_event) -> LLMResult` | Persists user message first, then runs `__process_history`. |
| `request_assistant_message(cancel_event) -> LLMResult` | Runs `__process_history` `answer_count` times sequentially; returns the last `LLMResult`. |
| `generate_plot(cancel_event) -> None` | Sends intro + `plot_generation_content` with `reasoning_effort="xhigh"`, strips XML tags, overwrites character `plot`. |
| `summarize(cancel_event) -> str` | Summarizes history + plot (without system prompt or intro), sets `last_scene_message=True` on prior last entry, appends `<summary>` agent message. |
| `generate_idea(idea, cancel_event) -> LLMResult` | Sends intro + last 32 messages + `idea_generation_content` + user idea (defaults to deepening current scene if blank), strips XML, appends `<director>` message; on upstream HTTP 500 persists the error as an assistant message and returns `is_error=True`. |
| `__process_history(cancel_event) -> LLMResult` | Filters (`current_scene_only=True`, `cap_history`), optionally thins (`full_history_for_last_n`), injects sticky note/plot/intro, runs ReAct tool loop, strips `<tag>...</tag>` blocks from final reply, and persists assistant message with `reasoning_content`. |

#### `ChatHistory` (`api/chat_history.py`)

Read/assembly layer separating history filtering, exponential thinning, and synthetic injection. Order matters: filter -> thin -> inject, so injected entries are never thinned out and sticky note positioning counts only messages actually sent.

| Field | Meaning |
| --- | --- |
| `INJECTED_STICKY_NOTE_TIMESTAMP = -1` | Sentinel timestamp on synthetic sticky note bubble; frontend routes deletes with `-1` to `POST /chat/plot/insert` with `""`. |

| Method | Summary |
| --- | --- |
| `build_system_prompt(include_intro=False, include_plot=False) -> str` | Returns system prompt, optionally appending `<intro>` (only when `send_intro` is true) and `<plot>`. Note: `__process_history` calls this with both `False` because intro and plot are injected as leading user messages instead. |
| `get_filtered_chat_history(clean_user_messages, filter_tools, filter_agent, from_timestamp, cap_history, current_scene_only)` | Walks backwards when `cap_history` or `current_scene_only` is set; stops before and excludes the newest `last_scene_message` entry (takes precedence over `cap_history`). |
| `get_injected_chat_history(history)` | Mutates `history` in place: inserts sticky note (`<plot>`, `timestamp=-1`) before the `sticky_note_pos`-th user message from the end (or appends at end when `0`), then prepends `<plot>` (`timestamp=0`) and `<intro>` (`timestamp=0`, only if `send_intro` is true) at index 0. |
| `get_recent_history(history, full_history_for_last_n=32)` | Exponentially thins older entries using step growth factor `exp(ln(2) / N)`. |
| `get_history(fromTimestamp=0, debug=False)` | Frontend display view: `debug=False` hides tool messages and strips `reasoning_content` while keeping `is_agent` entries; `debug=True` keeps everything raw. Always runs `get_injected_chat_history`. |
| `get_context(include_system_prompt, include_intro, include_history, include_plot, history_length)` | Builds Markdown-sectioned text (`# System Prompt`, `# Intro`, `# Plot`, `# Chat History`) using speaker labels `user_name`/`character_name` and `get_history_text` thinning. |

#### `LLMToolCollection` (`api/tool_collection.py`) & `BaseTool` (`api/base_tool.py`)

Dynamically imports every non-`__` `.py` file in `TOOLS_DIR` via `importlib`, instantiates all `BaseTool` subclasses with `(data_dir, config_manager, llm_service)`, and reflects methods decorated with `@llm_tool` into OpenAI function schemas (mapping Python annotations `int/float/str/bool` -> JSON Schema types, default `"string"`). `BaseTool._get_random_lines(filename, count)` samples lines from `DATA_DIR/<filename>`.

### Backend Persistence

#### `Repository` (`api/repository.py`) & `UserRepository` (`api/user_repository.py`)

`Repository` loads the full JSON list into `self.data` on init and rewrites the whole file on `save_changes()`. `encode_filename_part` uses unpadded URL-safe base64 to neutralize path traversal. `UserRepository` stores PBKDF2-HMAC-SHA256 hashes (100,000 iterations) in `users.json` and verifies with `secrets.compare_digest`.

#### `CharacterRepository` (`api/character_repository.py`)

Runs two in-place migrations on init (`__migrate_legacy_prompts` renames `plot_generation_prompt`/`idea_director_prompt`; `__migrate_legacy_thinking` converts `enable_thinking: False` to `reasoning_effort: "off"`). Unknown legacy keys left in older JSON files are harmlessly ignored on read/update.

| Field | Meaning |
| --- | --- |
| `DEFAULT_PLOT_GENERATION_SYSTEM_PROMPT`, `DEFAULT_PLOT_GENERATION_CONTENT`, `DEFAULT_SUMMARIZE_PROMPT`, `DEFAULT_IDEA_GENERATION_SYSTEM_PROMPT`, `DEFAULT_IDEA_GENERATION_CONTENT` | Fallback prompts returned whenever the corresponding character field is unset or empty. |
| `GENERATION_PROMPT_KEYS` | Tuple of the 5 customizable prompt keys cleared when saved empty. |

| Method | Summary |
| --- | --- |
| `get_send_intro(character) -> bool` | Returns whether `<intro>` is sent in chat; defaults to `True` when absent. |
| `get_*` getters (`get_sticky_note_pos`, `get_reasoning_effort`, `get_preserve_thinking`, `get_answer_count`, `get_full_history_for_last_n`, `get_cap_history`, prompt getters) | Return validated values with safe defaults (`sticky_note_pos -> 0`, `answer_count -> 1`, `preserve_thinking -> False`, `reasoning_effort -> None`). |
| `insert_character(...)` / `set_character_settings(character, **kwargs)` | Persist character settings; empty optional strings or `None`/out-of-range numbers pop keys so defaults apply. |
| `delete_character(name) -> bool` | Removes profile from `*_characters.json` and deletes `<b64_user>_<b64_char>.json` if present. |

#### `ChatRepository` (`api/chat_repository.py`) & `ConfigManager` (`api/config_manager.py`)

`ChatRepository` appends wall-clock millisecond entries (`int(1000 * time.time())`) and uses `timestamp` as the unique message identifier for edit/delete/scene-flag operations. Deleting a non-agent `user` message (`delete_user_message`) cascades through all subsequent non-user messages until the next `user` entry; deleting assistant, tool, or agent messages removes only that entry. `ConfigManager` reads/writes `system_config.json`, creates a default `llama-server` config if missing, and filters `get_available_models()` to entries with a truthy `url`.

### Backend Routers

- **`api/routers/chat.py`:** `_run_cancellable_inference(request, llm_lock, llm_service, fn, *args)` acquires `llm_lock`, runs `fn` in `asyncio.to_thread`, and concurrently polls `request.is_disconnected()` every `0.2 s` to set `cancel_event` and call `llm_service.abort_active_request()`. Used by `send_chat_message`, `generate_director_plot`, `generate_summary`, `generate_idea`, and `request_assistant_chat_message`.
- **`api/routers/auth.py`:** Issues `HttpOnly; Secure; SameSite=none` cookies (`access_token` 1 h, `refresh_token` 7 d) and provides `GET /accept-cert` for browser trust of self-signed local certificates.
- **`api/routers/characters.py` & `api/routers/system.py`:** Thin REST wrappers over `CharacterRepository` and `ConfigManager`.

### Frontend Core & Services

#### `api.ts` & `router.ts` (`frontend/src/`)

`api.ts` creates an Axios instance with `withCredentials: true` and `baseURL` from `localStorage.api_url` (default `https://localhost:8000`). Its response interceptor handles HTTP 401 by queuing concurrent failed requests while a single `POST /users/refresh` rotates cookies, retrying queued calls on success or redirecting to `/login` on failure. `router.ts` uses hash history (`createWebHashHistory`, required for single-file / GitHub Pages hosting) and runs a one-time `GET /characters` auth probe on the first navigation to any `meta.requiresAuth` route.

#### Service Classes (`frontend/src/services/`)

| Service | Summary |
| --- | --- |
| `LoginService` | Wraps `/users/auth` and `/users/logout`; updates `authState` and `localStorage.username`. |
| `CharacterListService` | Exports `Character` & `ReasoningEffort` types; `getCharacters()` fetches `/characters`. |
| `CharacterFormService` | Wraps `GET /characters` (client-side find by name), `POST`, `PUT`, `DELETE`, and `PATCH /answer-count`. |
| `ChatService` | Wraps all `/characters/{name}/chat*` routes; inference methods accept an optional `AbortSignal` forwarded to Axios. |
| `SystemService` | Wraps `GET /system/models` and `POST /system/model`. |

### Frontend Views & Components

| Component / View | Responsibility & Non-Obvious Behavior |
| --- | --- |
| `LoginView.vue` | On network error (`!error.response`, e.g. untrusted self-signed cert), saves credentials in `sessionStorage` (`temp_user`, `temp_pass`), redirects to `${baseUrl}/accept-cert?redirectUrl=...`, and auto-submits on return when `?certificateAccepted=true` is present. |
| `CharacterListView.vue` | Displays character list, user initial logout button, settings gear, and add button. |
| `SettingsView.vue` | Edits `localStorage.api_url` and switches active server endpoint via `SystemService.changeModel` (no restart wait). |
| `CharacterFormView.vue` | Creates/edits `Character` profiles, including the `send_intro` checkbox (defaults to `true` when absent). Explicitly copies known fields in `onMounted` and normalizes cleared `NUMERIC_FIELDS` (`full_history_for_last_n`, `cap_history`, `sticky_note_pos`) from `""`/`NaN` to `null` in `buildPayload`. |
| `ChatView.vue` | Orchestrates chat state, optimistic user/assistant message inserts, date separators (anchored to non-agent messages), `PLOT_SENTINEL_TS = -1` delete routing to `clearPlot()`, `CONTINUE_DIRECTOR_MESSAGE = "Continue"` flow, and `AbortController` instances for plot/summary cancellation. |
| `ChatHeader.vue` & `ChatMenu.vue` | Renders title, `contextTokens` pill, and burger menu (`Antwortanzahl`, `Debug-Nachrichten`, cancellable `Plot erzeugen` / `Zusammenfassen`, `Context anzeigen`, `Verlauf löschen`, `Einstellungen`). Menu auto-closes when plot/summary transitions from running to idle. |
| `ChatMessageBubble.vue` | Renders HTML-escaped bold/italic/code paragraphs, double-click or right-click/500 ms long-press context menu (`Editieren`, `Letzte Szenennachricht`), width-locked inline editor (`Ctrl/Cmd+Enter` saves, `Esc` cancels). |
| `AgentMessageBubble.vue` | Collapsible pill for `is_agent` entries; maps `<director>` -> 🎬, `<summary>` -> 📝, others (`<intro>`, `<plot>`) -> 🤖. Auto-expands in debug mode. |
| `ContextPanel.vue` & `TextViewerPanel.vue` | Fullscreen read-only overlay with clipboard copy (falls back to hidden textarea + `execCommand` on non-HTTPS origins). |
| `AsyncButton.vue` & `CancellableButton.vue` | `AsyncButton` disables and shows spinner until Promise settles. `CancellableButton` creates an `AbortController`, passes `signal` to `action(signal)`, reveals a stop glyph on hover while running, aborts on second click, and suppresses alerts when `axios.isCancel(error)` or `signal.aborted`. |

## Errors

| Situation | Behavior |
| --- | --- |
| Active model missing or lacks `url` in `system_config.json` | `get_llm_service` raises HTTP 503; startup logs a warning rather than crashing. |
| Upstream LLM HTTP 500 (e.g. `llama-server` PEG parser error) | `LLMService` extracts the error message from JSON (`error.message`/`error`/`detail`) or plain text, neutralizes `<`/`>` to `‹`/`›` so XML stripping keeps control-token names intact, and returns `LLMResult(content="⚠️ HTTP 500 (LLM-Server): ...", total_tokens=0, is_error=True)`. `CharacterAgent` persists it as an assistant message (without overwriting `plot`, marking `last_scene_message`, or continuing multi-answer/idea chains) so the user sees the error directly in chat. |
| Upstream LLM non-500 HTTP 4xx/5xx or unreachable host | `LLMService._send_remote` raises `ChatException`; `_run_cancellable_inference` maps it to HTTP 502. |
| Client aborts HTTP request mid-inference | Disconnect watcher cancels `httpx.AsyncClient` task (severing TCP to `llama-server`), raises HTTP 499, and skips persisting any partial assistant reply; frontend suppresses the error alert. |
| Model emits `<|eot|>` inside reasoning with empty `content` | `LLMService._continue_after_reasoning_only` sends one `continue_final_message="content"` retry; if the endpoint rejects continuation, logs a warning and returns the initial result. |
| Self-signed HTTPS certificate not yet trusted by browser | `LoginView` detects `!error.response`, caches credentials in `sessionStorage`, bounces through `GET /accept-cert`, and retries login automatically. |
| `access_token` expires during active session | Axios interceptor queues concurrent 401 requests, refreshes cookies once via `/users/refresh`, and replays all queued requests. |
| Tool plugin raises an exception during ReAct loop | `CharacterAgent.__handle_tool_call` catches it and returns `"Error during execution: ..."` as the tool message so the LLM can recover. |

## Pitfalls

- **Dual `docs/` vs `diagrams/` ownership:** `frontend/vite.config.ts` sets `outDir: '../docs'` with `emptyOutDir: true`, and `.githooks/pre-commit` rebuilds and stages `docs/` on every commit. Never place documentation assets inside `docs/` — keep rendered SVGs in `diagrams/`.
- **Sticky note sentinel `-1`:** `INJECTED_STICKY_NOTE_TIMESTAMP = -1` in `api/chat_history.py` and `PLOT_SENTINEL_TS = -1` in `frontend/src/views/ChatView.vue` must stay synchronized. Both `<intro>` and `<plot>` synthetic bubbles use `timestamp = 0`, so Vue keys use `${msg.timestamp}-${index}` and deleting them via `DELETE /chat/0` returns 404 (edit them in character settings instead).
- **Two places where `<intro>` can be omitted:** `send_intro` is checked in both `ChatHistory.__inject_intro` (chat injection, active path) and `ChatHistory.build_system_prompt` (if `include_intro=True` is passed). `CharacterAgent.generate_plot`, `generate_idea`, and `GET /chat/context` still read the stored `intro` text directly so plots can be generated even when `<intro>` is disabled in chat.
- **XML stripping on assistant output:** Both `CharacterAgent.__process_history` and `ChatHistory.get_filtered_chat_history` strip `<tag>...</tag>` segments from non-tool assistant messages (`r"<[^>]*>[^<]*<[^>]*>"`). Any angle-bracketed text containing a closing tag in an assistant reply will be removed.
- **Base64url filenames without padding:** Character and chat JSON filenames use `Repository.encode_filename_part` (URL-safe base64 stripped of `=`). Never construct paths with raw usernames or character names.
- **TypeScript 6 pin:** Do not bump `typescript` in `frontend/package.json` to 7.x until `vue-tsc` / `@volar/typescript` drops its dependency on the classic TypeScript JS compiler API.
- **Non-atomic JSON writes:** `Repository` reads the whole JSON file into memory on instantiation and overwrites it on `save_changes()`. Concurrent writes to the same user's file from overlapping non-locked requests (e.g. two simultaneous edits) can overwrite each other.
- **`reasoning_effort="off"` on Muse Glimmer:** Sending `"reasoning_effort": "none"` works on standard OpenAI-compatible models, but Muse Glimmer's `llama-server` template ignores `"none"` and falls back to strength `512` (per live test). Use `"low"` for minimal reasoning on Muse Glimmer.

## Extension Recipes

### Add a new per-character setting

1. `api/character_repository.py`: add field to `CharacterEntry`, getter method with default, parameter in `insert_character`, and branch in `set_character_settings`.
2. `api/schemas.py`: add field to `CharacterCreate` (with default) and `CharacterUpdate` (`Optional[...] = None`).
3. `api/routers/characters.py`: pass the new field in `create_character` (`update_character` forwards `update_data.model_dump(exclude_unset=True)` automatically).
4. `api/chat_history.py` or `api/character_agent.py`: read the setting via `character_repo.get_<setting>(self.character)`.
5. `frontend/src/services/CharacterListService.ts`: add property to `Character` interface.
6. `frontend/src/views/CharacterFormView.vue`: add form control, default in `formData`, explicit copy in `onMounted`, and add key to `NUMERIC_FIELDS` if it is a nullable number input.

### Add a new LLM tool plugin

1. Create `<name>.py` inside `TOOLS_DIR` (configured in `api/.env`).
2. Subclass `BaseTool` (from `base_tool`) and decorate tool methods with `@llm_tool`.
3. Provide explicit type annotations (`int`, `float`, `str`, `bool`) and a clear docstring — `LLMToolCollection.generate_tools_array` sends the docstring verbatim as the OpenAI tool description.
4. No server restart required: `LLMToolCollection` is scoped per request and scans `TOOLS_DIR` automatically.

### Add a new cancellable inference endpoint

1. `api/character_agent.py`: add method accepting `cancel_event: Optional[threading.Event] = None`, forward it to `self.llm_service.send_messages(...)`, and check `cancel_event.is_set()` before persisting.
2. `api/routers/chat.py`: add route invoking `_run_cancellable_inference(request, llm_lock, llm_service, agent.<method>, ...)`.
3. `frontend/src/services/ChatService.ts`: add method accepting `signal?: AbortSignal` and passing `{ signal }` to `api.post(...)`.
4. `frontend/src/views/ChatView.vue`: wire it to a `CancellableButton` (or manage an `AbortController` like `generateDirectorPlot`) and ignore `axios.isCancel(error)` in error handlers.
