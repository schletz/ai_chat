<template>
  <div class="header">
    <button class="icon-btn header-back" @click="$router.back()">←</button>
    <span>Einstellungen</span>
    <div style="width: 30px"></div>
  </div>

  <div class="content">
    <div class="box">
      <h3>Verbindung</h3>
      <div class="form-group">
        <label>API URL</label>
        <input v-model="apiUrl" type="text" placeholder="https://localhost:8000" />
      </div>
      <button @click="save" class="btn-save">Speichern</button>
      <div v-if="saved" class="success-msg">✅ Gespeichert!</div>
    </div>

    <div class="box" style="margin-top: 20px;">
      <h3>KI Modell</h3>
      <div v-if="isLoadingModels" style="color: #666;">Lade verfügbare Modelle...</div>

      <div v-else>
        <div class="form-group">
          <label>Aktives Modell wählen</label>
          <select v-model="selectedModelId" class="model-select">
            <option v-for="model in availableModels" :key="model.id" :value="model.id">
              {{ model.id }}
            </option>
          </select>

          <small class="hint-text" v-if="selectedModel">
            {{ selectedModel.url }}
          </small>
        </div>
      </div>

      <AsyncButton
        :action="changeModel"
        :disabled="isLoadingModels || !selectedModelId"
        customClass="btn-save"
        style="margin-top: 10px;"
      >
        Modell wechseln
      </AsyncButton>
      <div v-if="modelSaved" class="success-msg">✅ Modell gewechselt!</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from "vue";
import { updateApiUrl } from "../api";
import { SystemModel, SystemService } from "../services/SystemService";
import AsyncButton from "../components/AsyncButton.vue";

const systemService = new SystemService();

const apiUrl = ref("");
const saved = ref(false);
const modelSaved = ref(false);

const availableModels = ref<SystemModel[]>([]);
const selectedModelId = ref("");
const isLoadingModels = ref(true);

const selectedModel = computed(() => {
  return availableModels.value.find(m => m.id === selectedModelId.value);
});

onMounted(async () => {
  apiUrl.value = localStorage.getItem("api_url") || "https://localhost:8000";

  try {
    const data = await systemService.getModels();
    availableModels.value = data.models;
    selectedModelId.value = data.active_model_id;
  } catch (error) {
    console.error("Fehler beim Laden der Modelle:", error);
  } finally {
    isLoadingModels.value = false;
  }
});

const save = () => {
  updateApiUrl(apiUrl.value);
  saved.value = true;
  setTimeout(() => (saved.value = false), 2000);
};

const changeModel = async () => {
  await systemService.changeModel(selectedModelId.value);
  modelSaved.value = true;
  setTimeout(() => (modelSaved.value = false), 2000);
};
</script>

<style scoped>
.form-group {
  margin-bottom: 15px;
}

.form-group label {
  display: block;
  margin-bottom: 5px;
  font-weight: bold;
}

.form-group input {
  width: 100%;
  padding: 10px;
  border: 1px solid #ccc;
  border-radius: 5px;
  box-sizing: border-box;
}

.btn-save {
  padding: 10px 15px;
  background-color: #075e54;
  color: white;
  border: none;
  border-radius: 5px;
  cursor: pointer;
  width: 100%;
  font-size: 1rem;
  transition: background-color 0.2s;
}

.btn-save:disabled {
  background-color: #999;
  cursor: not-allowed;
}

.success-msg {
  margin-top: 10px;
  color: green;
  text-align: center;
}

.icon-btn {
  background: none;
  border: none;
  cursor: pointer;
  color: white;
}

.header-back {
  font-size: 1.5rem;
  padding: 0 10px 0 0;
}

.model-select {
  width: 100%;
  padding: 10px;
  border: 1px solid #ccc;
  border-radius: 5px;
  font-size: 1rem;
  background-color: white;
  font-family: inherit;
}

.hint-text {
  display: block;
  margin-top: 5px;
  color: #888;
  font-size: 0.8rem;
  word-break: break-all;
}
</style>
