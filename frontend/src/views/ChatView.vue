<template>
  <ChatHeader :name="name"
    :context-tokens="contextTokens"
    :answer-count="answerCount"
    :is-debug-mode="isDebugMode"
    @update-answer-count="onAnswerCountChange"
    @toggle-debug="toggleDebug"
    :is-generating-plot="isGeneratingPlot"
    @generate-director-plot="generateDirectorPlot" @cancel-director-plot="cancelDirectorPlot"
    :is-summarizing="isSummarizing"
    @generate-summary="summarizeHistory" @cancel-summary="cancelSummary"
    @open-context="openContextPanel"
    @clear-history="clearHistory" />

  <ContextPanel v-if="showContextPanel" :name="name" @close="showContextPanel = false" />

  <div class="content chat-window" ref="chatContainer">
    <template v-for="(msg, index) in messages" :key="`${msg.timestamp}-${index}`">
      <div v-if="showDateSeparator(index)" class="date-separator">
        <span>{{ formatDateSeparator(msg.timestamp) }}</span>
      </div>

      <AgentMessageBubble v-if="msg.is_agent" :message="msg" :debug-mode="isDebugMode" @delete="deleteMsg" />
      <ChatMessageBubble v-else :message="msg" @delete="deleteMsg" @edit="editMsg" @toggle-scene="toggleSceneMsg" />
    </template>
  </div>

  <div class="input-area">
    <div class="action-menu-wrapper">
      <button type="button" class="action-btn" :class="{ 'is-open': showActionsMenu }" @click="toggleActionsMenu"
        title="Antwort-Aktionen" aria-label="Antwort-Aktionen">
        ⋯
      </button>

      <template v-if="showActionsMenu">
        <div class="action-menu-backdrop" @click="showActionsMenu = false"></div>
        <div class="action-menu" role="menu">
          <CancellableButton :action="(signal) => runCancellableActionAndClose(requestAnswer, signal)"
            customClass="action-menu-item">
            <span class="action-menu-icon">↩</span>
            <span>Antworten</span>
          </CancellableButton>
          <CancellableButton :action="(signal) => runCancellableActionAndClose(continueRoleplay, signal)"
            customClass="action-menu-item">
            <span class="action-menu-icon">⏩</span>
            <span>Fortsetzen</span>
          </CancellableButton>
          <CancellableButton :action="(signal) => runCancellableActionAndClose(insertIdea, signal)"
            customClass="action-menu-item">
            <span class="action-menu-icon">💡</span>
            <span>Als Idee einfügen</span>
          </CancellableButton>
          <AsyncButton :action="() => runActionAndClose(insertAssistantMessage)" :disabled="!newMessage.trim()"
            customClass="action-menu-item">
            <span class="action-menu-icon">🤖</span>
            <span>Als Assistant-Nachricht einfügen</span>
          </AsyncButton>
          <AsyncButton :action="() => runActionAndClose(insertUserMessage)" :disabled="!newMessage.trim()"
            customClass="action-menu-item">
            <span class="action-menu-icon">🙋</span>
            <span>Als User-Nachricht einfügen</span>
          </AsyncButton>
          <AsyncButton :action="() => runActionAndClose(insertDirectorMessage)" :disabled="!newMessage.trim()"
            customClass="action-menu-item">
            <span class="action-menu-icon">🎬</span>
            <span>Director Nachricht einfügen</span>
          </AsyncButton>
        </div>
      </template>
    </div>

    <textarea ref="messageInput" v-model="newMessage"
      @keydown="handleKeydown"
      placeholder="Nachricht..." rows="2"></textarea>

    <CancellableButton ref="sendButtonRef" :action="send" :disabled="!newMessage.trim()"
      customClass="action-btn send-btn" title="Senden">
      ➤
    </CancellableButton>
  </div>
</template>

<script setup lang="ts">
import axios from "axios";
import { ref, onMounted, nextTick } from "vue";
import { ChatService, ChatMessage } from "../services/ChatService";
import { CharacterFormService } from "../services/CharacterFormService";
import AsyncButton from "../components/AsyncButton.vue";
import CancellableButton from "../components/CancellableButton.vue";
import ChatMessageBubble from "../components/ChatMessageBubble.vue";
import AgentMessageBubble from "../components/AgentMessageBubble.vue";
import ChatHeader from "../components/ChatHeader.vue";
import ContextPanel from "../components/ContextPanel.vue";

const props = defineProps<{ name: string }>();
const chatService = new ChatService(props.name);
const formService = new CharacterFormService();

const messages = ref<ChatMessage[]>([]);
const newMessage = ref("");
const chatContainer = ref<HTMLElement | null>(null);
const messageInput = ref<HTMLTextAreaElement | null>(null);
const sendButtonRef = ref<InstanceType<typeof CancellableButton> | null>(null);

// Reactive state for the debug flag toggling raw history display.
const isDebugMode = ref(false);

// Sentinel timestamp carried by the server-injected sticky note bubble.
const PLOT_SENTINEL_TS = -1;

// Director instruction stored by the "Fortsetzen" action before requesting a reply.
const CONTINUE_DIRECTOR_MESSAGE = "Continue with the next beat.\n\n**Pacing**\n- Drive the plot.\n- Each character only once per assistant turn.\n- Do not handle multiple topics at the same time.";

// Latest total_tokens reported by the server after an assistant turn.
const contextTokens = ref<number | null>(null);

// Mirrors the character's answer_count setting.
const answerCount = ref(1);

// Inline spinner state and abort controllers for plot generation & summarization.
const isGeneratingPlot = ref(false);
let plotAbortController: AbortController | null = null;

const isSummarizing = ref(false);
let summaryAbortController: AbortController | null = null;

// Controls visibility of the fullscreen context-inspection panel.
const showContextPanel = ref(false);

// Controls visibility of the assistant-action popover next to the message input.
const showActionsMenu = ref(false);

/** Toggles debug mode and reloads the chat to fetch unfiltered history. */
const toggleDebug = async () => {
  isDebugMode.value = !isDebugMode.value;
  await loadChat();
};

/** Reveals the fullscreen context-inspection panel. */
const openContextPanel = () => {
  showContextPanel.value = true;
};

/** Deletes the character's entire chat history after explicit confirmation. */
const clearHistory = async () => {
  if (!window.confirm("Soll der gesamte Nachrichtenverlauf wirklich gelöscht werden? Diese Aktion kann nicht rückgängig gemacht werden.")) {
    return;
  }
  try {
    await chatService.deleteAllMessages();
  } catch (error) {
    console.error("Failed to clear chat history", error);
    return;
  }
  await loadChat();
};

/** Initializes the chat by loading the character configuration and history. */
const initChat = async () => {
  try {
    const character = await formService.getCharacter(props.name);
    if (character) {
      answerCount.value = character.answer_count ?? 1;
    }
  } catch (error) {
    console.error("Failed to fetch character configuration for initialization.", error);
  }
  await loadChat();
};

/** Persists the answer count entered in the header menu. */
const onAnswerCountChange = async (newValue: number) => {
  const previous = answerCount.value;
  answerCount.value = newValue;
  try {
    await formService.updateAnswerCount(props.name, newValue);
  } catch (error) {
    console.error("Failed to update answer_count", error);
    answerCount.value = previous;
  }
};

/** Loads the full chat history; synthetic bubbles are injected by the server. */
const loadChat = async () => {
  const history = await chatService.getHistory(0, isDebugMode.value);
  messages.value = history;
  scrollToBottom();
};

/** Handles keyboard events, triggering the send action on Enter. */
const handleKeydown = (e: KeyboardEvent) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();

    if (newMessage.value.trim() && sendButtonRef.value) {
      const btnElement = sendButtonRef.value.$el as HTMLButtonElement;
      if (btnElement && !btnElement.disabled) {
        btnElement.click();
      }
    }
  }
};

/** Scrolls the chat container to the bottom after a DOM update cycle. */
const scrollToBottom = async () => {
  await nextTick();
  if (chatContainer.value) {
    chatContainer.value.scrollTop = chatContainer.value.scrollHeight;
  }
};

/** Determines whether to render a date separator before the given message index. */
const showDateSeparator = (index: number) => {
  const msg = messages.value[index];
  if (msg.is_agent) return false;

  let prevMsg: ChatMessage | null = null;
  for (let i = index - 1; i >= 0; i--) {
    if (!messages.value[i].is_agent) {
      prevMsg = messages.value[i];
      break;
    }
  }
  if (prevMsg === null) return true;

  const currentDate = new Date(msg.timestamp).setHours(0, 0, 0, 0);
  const prevDate = new Date(prevMsg.timestamp).setHours(0, 0, 0, 0);

  return currentDate !== prevDate;
};

/** Formats a message timestamp into a localized date header string. */
const formatDateSeparator = (timestamp: number) => {
  const date = new Date(timestamp);
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(yesterday.getDate() - 1);

  if (date.toDateString() === today.toDateString()) {
    return "Heute";
  } else if (date.toDateString() === yesterday.toDateString()) {
    return "Gestern";
  } else {
    return date.toLocaleDateString("de-DE", {
      weekday: "long",
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
    });
  }
};

/** Handles sending a user message and refreshing the chat state. */
const send = async (signal: AbortSignal) => {
  const text = newMessage.value;
  newMessage.value = "";

  if (messageInput.value) messageInput.value.style.height = "auto";

  const optimisticMessage: ChatMessage = { timestamp: Date.now(), role: "user", content: text };
  messages.value.push(optimisticMessage);
  scrollToBottom();

  try {
    const result = await chatService.sendMessage(text, signal);
    contextTokens.value = result.total_tokens;
  } finally {
    await loadChat();
  }
};

/** Inserts the typed text as an assistant message without triggering inference. */
const insertAssistantMessage = async () => {
  const text = newMessage.value;
  if (!text.trim()) return;
  newMessage.value = "";

  if (messageInput.value) messageInput.value.style.height = "auto";

  const optimisticMessage: ChatMessage = { timestamp: Date.now(), role: "assistant", content: text };
  messages.value.push(optimisticMessage);
  scrollToBottom();

  await chatService.addAssistantMessage(text);
  await loadChat();
};

/** Inserts the typed text as a user message without triggering inference. */
const insertUserMessage = async () => {
  const text = newMessage.value;
  if (!text.trim()) return;
  newMessage.value = "";

  if (messageInput.value) messageInput.value.style.height = "auto";

  const optimisticMessage: ChatMessage = { timestamp: Date.now(), role: "user", content: text };
  messages.value.push(optimisticMessage);
  scrollToBottom();

  await chatService.addUserMessage(text);
  await loadChat();
};

/** Inserts the typed text as a director instruction without triggering inference. */
const insertDirectorMessage = async () => {
  const text = newMessage.value.trim();
  if (!text) return;
  newMessage.value = "";

  if (messageInput.value) messageInput.value.style.height = "auto";

  await chatService.sendDirectorMessage(text);
  await loadChat();
};

/** Removes a message by timestamp, routing sticky-note sentinel deletes to clearPlot. */
const deleteMsg = async (timestamp: number) => {
  if (timestamp === PLOT_SENTINEL_TS) {
    try {
      await chatService.clearPlot();
    } catch (error) {
      console.error("Failed to clear plot", error);
      return;
    }
    await loadChat();
    return;
  }

  await chatService.deleteMessage(timestamp);
  await loadChat();
};

/** Persists an edited message via PATCH and refreshes the chat list. */
const editMsg = async (timestamp: number, content: string) => {
  try {
    await chatService.updateMessage(timestamp, content);
  } catch (error) {
    console.error("Failed to update message", error);
    return;
  }
  await loadChat();
};

/** Toggles the scene-boundary flag of a message via PATCH and refreshes the chat list. */
const toggleSceneMsg = async (timestamp: number, lastSceneMessage: boolean) => {
  try {
    await chatService.setLastSceneMessage(timestamp, lastSceneMessage);
  } catch (error) {
    console.error("Failed to update scene boundary", error);
    return;
  }
  await loadChat();
};

/** Requests an assistant turn on top of the current history. */
const requestAnswer = async (signal: AbortSignal) => {
  try {
    const result = await chatService.requestAssistantMessage(signal);
    contextTokens.value = result.total_tokens;
  } finally {
    await loadChat();
  }
};

/** Stores a "Continue" director message and requests an assistant turn. */
const continueRoleplay = async (signal: AbortSignal) => {
  await chatService.sendDirectorMessage(CONTINUE_DIRECTOR_MESSAGE);
  await loadChat();
  await requestAnswer(signal);
};

/** Turns the typed text into a plot instruction and requests an assistant turn. */
const insertIdea = async (signal: AbortSignal) => {
  const text = newMessage.value.trim();
  newMessage.value = "";

  if (messageInput.value) messageInput.value.style.height = "auto";

  const result = await chatService.generateIdea(text, signal);
  await loadChat();
  if (!result.is_error) {
    await requestAnswer(signal);
  }
};

/** Triggers backend generation of a director plot. */
const generateDirectorPlot = async () => {
  const controller = new AbortController();
  plotAbortController = controller;
  isGeneratingPlot.value = true;
  try {
    await chatService.generateDirectorPlot(controller.signal);
    await loadChat();
  } catch (error) {
    if (!controller.signal.aborted && !axios.isCancel(error)) {
      console.error("Failed to generate director plot", error);
    }
  } finally {
    if (plotAbortController === controller) {
      plotAbortController = null;
    }
    isGeneratingPlot.value = false;
  }
};

/** Aborts an in-flight plot generation HTTP request. */
const cancelDirectorPlot = () => {
  plotAbortController?.abort();
};

/** Triggers backend summarization of the session. */
const summarizeHistory = async () => {
  const controller = new AbortController();
  summaryAbortController = controller;
  isSummarizing.value = true;
  try {
    await chatService.generateSummary(controller.signal);
    await loadChat();
  } catch (error) {
    if (!controller.signal.aborted && !axios.isCancel(error)) {
      console.error("Failed to summarize chat history", error);
    }
  } finally {
    if (summaryAbortController === controller) {
      summaryAbortController = null;
    }
    isSummarizing.value = false;
  }
};

/** Aborts an in-flight summarization HTTP request. */
const cancelSummary = () => {
  summaryAbortController?.abort();
};

/** Toggles the assistant-action popover anchored above the input area. */
const toggleActionsMenu = () => {
  showActionsMenu.value = !showActionsMenu.value;
};

/** Runs a popover action and closes the menu once it resolves. */
const runActionAndClose = async (action: () => Promise<void>) => {
  await action();
  showActionsMenu.value = false;
};

/** Runs a cancellable popover action and closes the menu once it resolves. */
const runCancellableActionAndClose = async (
  action: (signal: AbortSignal) => Promise<void>,
  signal: AbortSignal
) => {
  await action(signal);
  showActionsMenu.value = false;
};

onMounted(() => {
  initChat();
});
</script>

<style scoped>
.chat-window {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.input-area {
  padding: 10px;
  background: #f0f0f0;
  display: flex;
  gap: 8px;
  align-items: flex-end;
}

.input-area input {
  flex: 1;
  padding: 12px 15px;
  border-radius: 25px;
  border: 1px solid #ccc;
  font-size: 1rem;
  outline: none;
}

.action-btn {
  width: 45px;
  height: 45px;
  box-sizing: border-box;
  border-radius: 50%;
  border: none;
  background-color: #075e54;
  color: white;
  font-size: 1.2rem;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color 0.2s;
}

.action-btn:disabled {
  background-color: #a0a0a0;
  cursor: default;
}

.action-btn:active:not(:disabled) {
  background-color: #128c7e;
}

.send-btn {
  font-size: 1.4rem;
  padding-left: 4px;
}

.action-menu-wrapper {
  position: relative;
  flex-shrink: 0;
}

.action-btn.is-open {
  background-color: #128c7e;
}

.action-menu-backdrop {
  position: fixed;
  inset: 0;
  background: transparent;
  z-index: 20;
}

.action-menu {
  position: absolute;
  bottom: calc(100% + 8px);
  left: 0;
  min-width: 200px;
  background: #fff;
  border-radius: 10px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.18);
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  z-index: 30;
}

.action-menu .action-menu-item {
  display: flex;
  align-items: center;
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  border: none;
  background: none;
  border-radius: 8px;
  font-size: 0.95rem;
  font-family: inherit;
  color: #222;
  text-align: left;
  cursor: pointer;
}

.action-menu .action-menu-item:hover {
  background: #f0f0f0;
}

.action-menu .action-menu-item :deep(.content) {
  justify-content: flex-start;
  width: 100%;
  gap: 10px;
}

.action-menu .action-menu-item :deep(.spinner) {
  border-color: rgba(7, 94, 84, 0.25);
  border-top-color: #075e54;
}

.action-menu-icon {
  font-size: 1.1rem;
  width: 1.4rem;
  text-align: center;
  flex-shrink: 0;
}

.msg-actions {
  font-size: 0.8rem;
  margin-top: 5px;
  text-align: right;
}

.input-area textarea {
  flex: 1;
  padding: 10px 15px;
  border-radius: 20px;
  border: 1px solid #ccc;
  font-size: 1rem;
  outline: none;
  resize: none;
  font-family: inherit;
  line-height: 1.4;
  overflow-y: auto;
  box-sizing: border-box;
  scrollbar-width: thin;
}

.user {
  color: #5b8c5a;
}

.assistant {
  color: #999;
}

.date-separator {
  display: flex;
  justify-content: center;
  margin: 15px 0 10px 0;
  width: 100%;
}

.date-separator span {
  background-color: #e1f3fb;
  color: #555;
  font-size: 0.8rem;
  font-weight: bold;
  padding: 6px 14px;
  border-radius: 12px;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.1);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
</style>
