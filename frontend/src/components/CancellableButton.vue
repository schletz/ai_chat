<template>
  <button
    :type="type || 'button'"
    :class="['cancellable-btn', customClass, { 'is-running': isInternalLoading }]"
    :disabled="isCancelling || (disabled && !isInternalLoading)"
    :title="isInternalLoading ? cancelTitle : title"
    @click="handleClick"
  >
    <!-- While cancelling, show a neutral spinner until the aborted promise settles. -->
    <span v-if="isCancelling" class="spinner"></span>
    <!-- While the action runs the button doubles as a cancel control: the spinner
         signals progress and the stop glyph is revealed on hover/focus. -->
    <span v-else-if="isInternalLoading" class="running">
      <span class="spinner"></span>
      <span class="cancel-icon" aria-hidden="true">✕</span>
    </span>
    <span v-else class="content"><slot></slot></span>
  </button>
</template>

<script setup lang="ts">
import axios from "axios";
import { ref } from "vue";

/**
 * Button that runs an async action with an AbortSignal and, while it is in
 * flight, turns into a cancel control. A second click aborts the HTTP request,
 * causing the backend to cancel the active upstream LLM request.
 */
const props = defineProps<{
  /** Action to execute on the first click. Receives an AbortSignal for HTTP cancellation. */
  action: (signal: AbortSignal) => Promise<void>;
  /** Disables the button when true. Ignored while the action runs so it stays cancellable. */
  disabled?: boolean;
  /** Title attribute shown while the button is idle. */
  title?: string;
  /** Title attribute shown while the action runs, hinting at the cancel action. */
  cancelTitle?: string;
  /** Additional CSS classes applied to the button element. */
  customClass?: string;
  /** HTML button type (button, submit, reset). Defaults to 'button'. */
  type?: "button" | "submit" | "reset";
}>();

const isInternalLoading = ref(false);
const isCancelling = ref(false);
let activeController: AbortController | null = null;

/** Title shown while running; falls back to a German default. */
const cancelTitle = props.cancelTitle ?? "Abbrechen";

/**
 * Routes clicks depending on the current state: starts the action when idle,
 * or aborts the active AbortController when the action is already running.
 */
const handleClick = async () => {
  if (isInternalLoading.value) {
    cancel();
    return;
  }
  if (props.disabled) return;

  const controller = new AbortController();
  activeController = controller;
  isInternalLoading.value = true;
  try {
    await props.action(controller.signal);
  } catch (error) {
    // Suppress alerts for user-initiated HTTP aborts.
    if (!controller.signal.aborted && !axios.isCancel(error)) {
      console.error("Error during action execution:", error);
      alert("Action failed. Please check your connection.");
    }
  } finally {
    if (activeController === controller) {
      activeController = null;
    }
    isInternalLoading.value = false;
    isCancelling.value = false;
  }
};

/** Aborts the in-flight HTTP request. */
const cancel = () => {
  if (isCancelling.value || !activeController) return;
  isCancelling.value = true;
  activeController.abort();
};
</script>

<style scoped>
.cancellable-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  line-height: 1;
  padding: 0;
  appearance: none;
  -webkit-appearance: none;
}

.spinner {
  width: 20px;
  height: 20px;
  border: 3px solid rgba(255, 255, 255, 0.3);
  border-top-color: inherit;
  border-radius: 50%;
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.content {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  line-height: 1;
}

/* Wrapper stacking the progress spinner and the hover-revealed stop glyph. */
.running {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
}

/* The stop glyph overlays the spinner and only appears on hover/focus so the
   running state stays calm until the user intends to cancel. */
.cancel-icon {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.95em;
  opacity: 0;
  transition: opacity 0.15s;
}

.is-running:hover .cancel-icon,
.is-running:focus-visible .cancel-icon {
  opacity: 1;
}

/* Fade the spinner out on hover so the stop glyph reads clearly. */
.is-running:hover .running .spinner,
.is-running:focus-visible .running .spinner {
  opacity: 0.25;
}
</style>
