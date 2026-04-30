<template>
  <TextViewerPanel title="🔎 Context" :text="contextDisplay" :copyable="context !== null"
    @close="$emit('close')" />
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from "vue";
import { ChatService } from "../services/ChatService";
import TextViewerPanel from "./TextViewerPanel.vue";

/**
 * Fullscreen overlay that shows the assembled chat context in a read-only
 * textarea for debugging and analysis.
 */
const props = defineProps<{
  /** Character name used to scope the context request to the right chat. */
  name: string;
}>();

defineEmits<{
  /** Requests the panel be closed. */
  (e: "close"): void;
}>();

const chatService = new ChatService(props.name);

const context = ref<string | null>(null);
const errorMessage = ref<string | null>(null);

const contextDisplay = computed(() => {
  if (errorMessage.value !== null) return errorMessage.value;
  if (context.value === null) return "Lade Context …";
  return context.value;
});

onMounted(async () => {
  try {
    context.value = await chatService.getContext();
  } catch (error) {
    console.error("Failed to load chat context", error);
    errorMessage.value = "Context konnte nicht geladen werden.";
  }
});
</script>
