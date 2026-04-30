<template>
  <div class="header">
    <button class="icon-btn header-back" @click="goBack" title="Zurück" aria-label="Zurück">←</button>
    <div class="header-title">
      <span class="header-name">{{ name }}</span>
    </div>

    <div class="header-right">
      <span v-if="contextTokens !== null" class="token-display"
        :title="`Tokens im aktuellen Kontext: ${contextTokens.toLocaleString('de-DE')}`">
        <span class="token-icon">🧮</span>
        <span class="token-text">{{ contextTokens.toLocaleString('de-DE') }}</span>
      </span>
      <button class="icon-btn menu-btn" :class="{ 'is-open': showMenu }" @click="toggleMenu" title="Menü"
        aria-label="Menü öffnen">☰</button>
    </div>

    <ChatMenu v-if="showMenu"
      :answer-count="answerCount"
      :is-debug-mode="isDebugMode"
      :is-generating-plot="isGeneratingPlot"
      :is-summarizing="isSummarizing"
      @update-answer-count="$emit('update-answer-count', $event)"
      @toggle-debug="$emit('toggle-debug')"
      @generate-director-plot="$emit('generate-director-plot')"
      @cancel-director-plot="$emit('cancel-director-plot')"
      @generate-summary="$emit('generate-summary')"
      @cancel-summary="$emit('cancel-summary')"
      @open-context="onOpenContext"
      @clear-history="onClearHistory"
      @open-settings="onOpenSettings" @close="closeMenu" />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { useRouter } from "vue-router";
import ChatMenu from "./ChatMenu.vue";

/**
 * Chat header bar. Owns only the open/close state of its burger submenu and
 * performs purely navigational actions (back, settings) itself; every other
 * concern is driven by props and reported back to the parent view via events.
 */
const props = defineProps<{
  /** Character name shown in the title and used for the settings route. */
  name: string;
  /** Latest context token count, or null before the first assistant turn. */
  contextTokens: number | null;
  /** Number of assistant answers per request, forwarded to the submenu number field. */
  answerCount: number;
  /** Whether debug message mode is active. */
  isDebugMode: boolean;
  /** Whether a director plot is currently being generated, driving the menu spinner. */
  isGeneratingPlot: boolean;
  /** Whether the history is currently being summarized, driving the menu spinner. */
  isSummarizing: boolean;
}>();

const emit = defineEmits<{
  (e: "update-answer-count", value: number): void;
  (e: "toggle-debug"): void;
  (e: "generate-director-plot"): void;
  (e: "cancel-director-plot"): void;
  (e: "generate-summary"): void;
  (e: "cancel-summary"): void;
  (e: "open-context"): void;
  (e: "clear-history"): void;
}>();

const router = useRouter();

// Local open/close state for the submenu; the burger button toggles it.
const showMenu = ref(false);

const toggleMenu = () => {
  showMenu.value = !showMenu.value;
};

const closeMenu = () => {
  showMenu.value = false;
};

/** Navigates back to the character list. */
const goBack = () => router.push("/");

// Plot generation and summarizing keep the submenu open so their inline spinner
// stays visible while the backend works. The watcher below dismisses the menu
// once the running operation finishes.
watch(
  () => props.isGeneratingPlot || props.isSummarizing,
  (running, wasRunning) => {
    if (wasRunning && !running) {
      showMenu.value = false;
    }
  }
);

const onOpenContext = () => {
  showMenu.value = false;
  emit("open-context");
};

const onClearHistory = () => {
  showMenu.value = false;
  emit("clear-history");
};

const onOpenSettings = () => {
  showMenu.value = false;
  router.push(`/character/${props.name}/edit`);
};
</script>

<style scoped>
/* Establishes the positioning context for the absolutely placed submenu. */
.header {
  position: relative;
}

.icon-btn {
  background: none;
  border: none;
  cursor: pointer;
  opacity: 0.5;
  font-size: 1rem;
  padding: 0;
}

.icon-btn:hover {
  opacity: 1;
}

/* Burger button that opens the submenu; rendered at full opacity for prominence */
.menu-btn {
  color: white;
  font-size: 1.4rem;
  line-height: 1;
  opacity: 0.85;
}

.menu-btn:hover,
.menu-btn.is-open {
  opacity: 1;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* Token counter pill, matches the visual language of the other header chips */
.token-display {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: white;
  font-size: 0.75rem;
  padding: 2px 8px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.12);
  user-select: none;
  white-space: nowrap;
}

.token-icon {
  font-size: 0.85rem;
}

.token-text {
  font-variant-numeric: tabular-nums;
  font-weight: bold;
  letter-spacing: 0.3px;
}

/* Back arrow rendered as a chunky chevron, matching the form view's header-back styling */
.header-back {
  color: white;
  font-size: 1.6rem;
  line-height: 1;
  padding: 0 6px 0 0;
  opacity: 1;
}

.header-back:hover {
  opacity: 0.75;
}

.header-title {
  flex: 1;
  display: flex;
  align-items: center;
  min-width: 0;
  margin-left: 4px;
}

.header-name {
  font-weight: bold;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
</style>
