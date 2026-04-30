<template>
  <div class="header">
    <div class="header-left">
      <button class="icon-btn header-back" @click="$router.back()">←</button>
      <span class="header-title">{{ isEditMode ? "Charakter bearbeiten" : "Neuer Charakter" }}</span>
    </div>

    <div class="header-right">
      <AsyncButton type="button" :action="save" :disabled="isFetching" customClass="header-action header-save">
        Speichern
      </AsyncButton>

      <AsyncButton v-if="isEditMode" :action="confirmDelete" customClass="icon-btn header-delete"
        title="Charakter löschen">
        🗑️
      </AsyncButton>
    </div>
  </div>

  <div class="content form-content">
    <div class="box form-box">
      <div v-if="isFetching" style="text-align: center; padding: 20px; color: #666">
        Lade Daten...
      </div>

      <form v-else @submit.prevent class="flex-form">
        <div class="params-grid">
          <div class="form-group">
            <label>Name</label>
            <input v-model="formData.name" type="text" required :disabled="isEditMode" />
            <small v-if="isEditMode" class="hint">Der Name kann nachträglich nicht geändert werden.</small>
          </div>

          <div class="form-group">
            <label>Name des Characters</label>
            <input v-model="formData.character_name" type="text" />
            <small class="hint">Optional. Wird dem LLM in der History anstelle von ASSISTANT als Sprecher angezeigt. Leer lassen, um ASSISTANT zu verwenden.</small>
          </div>

          <div class="form-group">
            <label>Name des Users</label>
            <input v-model="formData.user_name" type="text" />
            <small class="hint">Optional. Wird dem LLM in der History anstelle von USER als Sprecher angezeigt. Leer lassen, um USER zu verwenden.</small>
          </div>
        </div>

        <div class="prompt-grid">
          <div class="form-group prompt-group">
            <label>System Prompt</label>
            <textarea
              v-model="formData.system_prompt"
              class="prompt-textarea"
              required
              placeholder="Du bist ein hilfreicher Assistent..."
              spellcheck="false"
            ></textarea>
          </div>

          <div class="form-group">
            <label>Intro</label>
            <textarea
              v-model="formData.intro"
              class="intro-textarea"
              placeholder="Optionale Rahmenhandlung, die dem Modell vor der Zusammenfassung als Kontext mitgegeben wird."
            ></textarea>
            <div class="checkbox-group intro-toggle">
              <label>
                <input type="checkbox" v-model="formData.send_intro" />
                Intro senden
              </label>
            </div>
            <small class="hint">
              Beschreibt das Setting bzw. die Rahmenhandlung des Rollenspiels. Ist „Intro senden“
              aktiviert, wird der Text als &lt;intro&gt;-Block im Chat an das LLM gesendet.
            </small>
          </div>

          <div class="form-group">
            <label>Plot</label>
            <textarea
              v-model="formData.plot"
              class="intro-textarea"
              placeholder="Der aktuelle Plot des Rollenspiels. Wird beim Generieren eines Plots automatisch überschrieben."
            ></textarea>
            <small class="hint">
              Wird im Chat als &lt;plot&gt;-Block injiziert. Beim Generieren eines Plots wird das
              Feld automatisch überschrieben. Leer lassen, um nichts einzufügen.
            </small>
          </div>

          <div class="form-group">
            <label>System Prompt für die Plot-Generierung</label>
            <textarea
              v-model="formData.plot_generation_system_prompt"
              class="intro-textarea"
              placeholder="Rolle und Regeln des Directors, z. B. „Du bist ein Director für Rollenspiele.“ Leer lassen, um den Standard-Prompt zu verwenden."
            ></textarea>
            <small class="hint">
              Wird bei der Plot-Generierung als System Prompt gesendet und legt Rolle und Regeln
              des Directors fest. Leer lassen, um den eingebauten Standard-Prompt zu verwenden.
            </small>
          </div>

          <div class="form-group">
            <label>Content für die Plot-Generierung</label>
            <textarea
              v-model="formData.plot_generation_content"
              class="intro-textarea"
              placeholder="Aufgabe samt Ideen, altem Plot usw., die nach dem Kontext als User-Nachricht gesendet wird. Leer lassen, um den Standard-Content zu verwenden."
            ></textarea>
            <small class="hint">
              Wird als User-Nachricht nach dem Kontext (Intro) gesendet und löst die Plot-Generierung
              aus. Die Anweisung steht so am Ende des Kontexts und wird durch die Nähe (Recency) besser
              beachtet. Leer lassen, um den eingebauten Standard-Content zu verwenden.
            </small>
          </div>

          <div class="form-group">
            <label>Sticky Note</label>
            <textarea
              v-model="formData.sticky_note"
              class="intro-textarea"
              placeholder="Eine Notiz, die das Rollenspiel steuert."
            ></textarea>
            <div class="sticky-note-pos-row">
              <label>Position der Sticky Note</label>
              <input v-model.number="formData.sticky_note_pos" type="number" min="0" step="1" placeholder="z. B. 1" />
            </div>
            <small class="hint">
              Steuert die kommenden Antworten und wird beim Inferencing nahe dem Ende des Kontexts
              eingefügt. Ein guter Platz für einen Plot. Leer lassen, um nichts einzufügen.
              Die Position gibt an, dass die Note vor der n. letzten Usernachricht eingefügt wird.
              0 (Standard) sendet die Note als letzten Eintrag an das LLM, 1 setzt sie
              direkt vor die letzte User-Nachricht. Leer lassen entspricht 0.
            </small>
          </div>

          <div class="form-group">
            <label>Prompt für die Zusammenfassung</label>
            <textarea
              v-model="formData.summarize_prompt"
              class="intro-textarea"
              placeholder="Anweisung, die nach der Chat-History angehängt wird und die Zusammenfassung auslöst. Leer lassen, um den Standard-Prompt zu verwenden."
            ></textarea>
            <small class="hint">
              Wird beim Zusammenfassen der Session nach der Chat-History an das LLM angehängt.
              Leer lassen, um den eingebauten Standard-Prompt zu verwenden.
            </small>
          </div>

          <div class="form-group">
            <label>System Prompt für die Ideen-Generierung</label>
            <textarea
              v-model="formData.idea_generation_system_prompt"
              class="intro-textarea"
              placeholder="Rolle und Regeln des Directors, der aus einer Idee des Users eine Plot-Anweisung macht. Leer lassen, um den Standard-Prompt zu verwenden."
            ></textarea>
            <small class="hint">
              Wird beim Einfügen einer Idee als System Prompt gesendet und legt Rolle und Regeln
              des Directors fest. Leer lassen, um den eingebauten Standard-Prompt zu verwenden.
            </small>
          </div>

          <div class="form-group">
            <label>Content für die Ideen-Generierung</label>
            <textarea
              v-model="formData.idea_generation_content"
              class="intro-textarea"
              placeholder="Aufgabe, die zwischen Kontext und Idee des Users steht. Leer lassen, um den Standard-Content zu verwenden."
            ></textarea>
            <small class="hint">
              Wird als User-Nachricht nach dem Kontext (Intro, letzte Nachrichten) gesendet;
              die Idee des Users wird in einer neuen Zeile direkt dahinter angehängt. Leer lassen,
              um den eingebauten Standard-Content zu verwenden.
            </small>
          </div>
        </div>

        <div class="params-grid">
          <div class="form-group">
            <label>Vollständig gesendete letzte Elemente</label>
            <input v-model.number="formData.full_history_for_last_n" type="number" min="0" step="1" placeholder="z. B. 1" />
            <small class="hint">
              Sendet diese Anzahl an Elementen vollständig, ältere Einträge werden je nach Alter ausgelassen. Leer lassen, um alle zu senden.
            </small>
          </div>

          <div class="form-group">
            <label>Maximale History-Länge</label>
            <input v-model.number="formData.cap_history" type="number" min="0" step="1" placeholder="z. B. 50" />
            <small class="hint">
              Begrenzt die Gesamtzahl der zuletzt gesendeten History-Einträge (alle Rollen),
              die an das LLM übergeben werden; leer lassen, um die komplette History zu senden.
            </small>
          </div>

          <div class="form-group">
            <label for="reasoning-effort">Effort</label>
            <select id="reasoning-effort" v-model="formData.reasoning_effort">
              <option :value="null">Nicht gesetzt</option>
              <option value="off">Off</option>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="xhigh">XHigh</option>
            </select>
            <small class="hint">
              Steuert den Reasoning-Aufwand des Modells. „Nicht gesetzt“ überlässt die Einstellung dem Server; „Off“ deaktiviert das Reasoning.
            </small>
          </div>

          <div class="form-group">
            <label>Preserve thinking</label>
            <div class="checkbox-group">
              <label>
                <input type="checkbox" v-model="formData.preserve_thinking" />
                Reasoning aus der History mitsenden
              </label>
            </div>
            <small class="hint">
              Legt fest, ob das gespeicherte Reasoning (reasoning_content) aus vergangenen Antworten an das LLM gesendet wird.
            </small>
          </div>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from "vue";
import { useRouter, useRoute } from "vue-router";
import { CharacterFormService } from "../services/CharacterFormService";
import { Character } from "../services/CharacterListService";
import AsyncButton from "../components/AsyncButton.vue";

const router = useRouter();
const route = useRoute();
const formService = new CharacterFormService();

const characterName = computed(() => route.params.name as string | undefined);
const isEditMode = computed(() => !!characterName.value);

const isFetching = ref(false);

const formData = ref<Character>({
  name: "",
  character_name: "",
  user_name: "",
  system_prompt: "",
  intro: "",
  send_intro: true,
  plot: "",
  plot_generation_system_prompt: "",
  plot_generation_content: "",
  sticky_note: "",
  sticky_note_pos: null,
  summarize_prompt: "",
  idea_generation_system_prompt: "",
  idea_generation_content: "",
  reasoning_effort: null,
  preserve_thinking: false,
  full_history_for_last_n: null,
  cap_history: null,
});

/** Fetches existing character data on mount if in edit mode. */
onMounted(async () => {
  if (isEditMode.value && characterName.value) {
    isFetching.value = true;
    try {
      const existingChar = await formService.getCharacter(characterName.value);
      if (existingChar) {
        formData.value = {
          name: existingChar.name,
          character_name: existingChar.character_name ?? "",
          user_name: existingChar.user_name ?? "",
          system_prompt: existingChar.system_prompt ?? "",
          intro: existingChar.intro ?? "",
          send_intro: existingChar.send_intro ?? true,
          plot: existingChar.plot ?? "",
          plot_generation_system_prompt: existingChar.plot_generation_system_prompt ?? "",
          plot_generation_content: existingChar.plot_generation_content ?? "",
          sticky_note: existingChar.sticky_note ?? "",
          sticky_note_pos: existingChar.sticky_note_pos ?? null,
          summarize_prompt: existingChar.summarize_prompt ?? "",
          idea_generation_system_prompt: existingChar.idea_generation_system_prompt ?? "",
          idea_generation_content: existingChar.idea_generation_content ?? "",
          reasoning_effort: existingChar.reasoning_effort ?? null,
          preserve_thinking: existingChar.preserve_thinking ?? false,
          full_history_for_last_n: existingChar.full_history_for_last_n ?? null,
          cap_history: existingChar.cap_history ?? null,
        };
      }
    } catch (error) {
      console.error("Fehler beim Laden des Charakters", error);
    } finally {
      isFetching.value = false;
    }
  }
});

/** Optional numeric fields whose inputs may be cleared by the user. */
const NUMERIC_FIELDS = [
  "full_history_for_last_n",
  "cap_history",
  "sticky_note_pos",
] as const;

/**
 * Builds a clean payload for the API. Normalizes cleared numeric inputs from
 * empty strings / NaN to null so optional fields are cleanly unset.
 */
const buildPayload = (): Character => {
  const payload: Record<string, unknown> = { ...formData.value };
  for (const field of NUMERIC_FIELDS) {
    const value = payload[field];
    if (value === "" || value === undefined || (typeof value === "number" && Number.isNaN(value))) {
      payload[field] = null;
    }
  }
  if (payload.reasoning_effort === "" || payload.reasoning_effort === undefined) {
    payload.reasoning_effort = null;
  }
  return payload as unknown as Character;
};

/** Handles saving the character form and navigates back. */
const save = async () => {
  const payload = buildPayload();
  if (isEditMode.value && characterName.value) {
    await formService.updateCharacter(characterName.value, payload);
  } else {
    await formService.createCharacter(payload);
  }
  router.back();
};

/** Prompts for confirmation before deleting the current character. */
const confirmDelete = async () => {
  if (confirm(`Möchtest du ${characterName.value} wirklich löschen?`)) {
    await formService.deleteCharacter(characterName.value!);
    router.push("/");
  }
};
</script>

<style scoped>
.form-group {
  margin-bottom: 20px;
}

.form-group label {
  display: block;
  margin-bottom: 5px;
  font-weight: bold;
  color: #333;
}

.form-group input[type="text"],
.form-group select,
.form-group textarea {
  width: 100%;
  padding: 12px;
  border: 1px solid #ccc;
  border-radius: 8px;
  box-sizing: border-box;
  font-family: inherit;
  font-size: 1rem;
  background-color: #fff;
}

.form-group input[type="text"]:disabled {
  background-color: #f5f5f5;
  color: #888;
  cursor: not-allowed;
}

.checkbox-group label {
  display: flex;
  align-items: center;
  font-weight: normal;
  cursor: pointer;
  color: #333;
}

.checkbox-group input {
  margin-right: 10px;
  width: 18px;
  height: 18px;
  accent-color: #075e54;
}

.intro-toggle {
  margin-top: 8px;
}

.hint {
  color: #888;
  display: block;
  margin-top: 5px;
  font-size: 0.85rem;
  line-height: 1.3;
}

.header-left {
  display: flex;
  align-items: center;
  min-width: 0;
}

.header-title {
  font-weight: bold;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.header-action {
  padding: 8px 16px;
  border: none;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.95rem;
  font-weight: bold;
  white-space: nowrap;
  transition: background-color 0.2s;
}

.header-action:disabled {
  opacity: 0.6;
  cursor: default;
}

.header-save {
  background-color: #ffffff;
  color: #075e54;
}

.header-save:hover:not(:disabled) {
  background-color: #e6f0ee;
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
  flex-shrink: 0;
}

.header-delete {
  font-size: 1.3rem;
  color: #ffcccc;
  transition: transform 0.2s;
}

.header-delete:hover:not(:disabled) {
  transform: scale(1.1);
  color: #ff4444;
}

@media (max-width: 600px) {
  .header {
    padding: 10px;
    gap: 8px;
  }

  .header-back {
    font-size: 1.3rem;
    padding: 0 6px 0 0;
  }

  .header-right {
    gap: 6px;
  }

  .header-action {
    padding: 6px 10px;
    font-size: 0.8rem;
  }

  .header-delete {
    font-size: 1.1rem;
  }
}

.form-content {
  display: flex;
  flex-direction: column;
  height: calc(100dvh - 70px);
  box-sizing: border-box;
}

.form-box {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.flex-form {
  display: flex;
  flex-direction: column;
  flex: 1;
}

.prompt-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(50em, 100%), 1fr));
  gap: 15px;
  margin-bottom: 20px;
  align-items: start;
}

.prompt-grid .form-group {
  margin-bottom: 0;
}

.prompt-group {
  display: flex;
  flex-direction: column;
  min-height: 150px;
  transition: min-height 0.25s ease;
}

.prompt-group:focus-within {
  min-height: min(70vh, 600px);
}

.form-group textarea.prompt-textarea {
  flex: 1;
  resize: none;
  outline: none;
  font-family: "Cascadia Code", "Cascadia Mono", "JetBrains Mono", "Fira Code", "SF Mono", Consolas, Menlo, Monaco, "Ubuntu Mono", "Liberation Mono", monospace;
  font-size: 13px;
  line-height: 1.5;
}

.form-group textarea.intro-textarea {
  min-height: 120px;
  resize: vertical;
  font-family: "Cascadia Code", "Cascadia Mono", "JetBrains Mono", "Fira Code", "SF Mono", Consolas, Menlo, Monaco, "Ubuntu Mono", "Liberation Mono", monospace;
  font-size: 13px;
  line-height: 1.5;
  transition: min-height 0.25s ease;
}

.form-group textarea.intro-textarea:focus {
  min-height: min(60vh, 420px);
}

.params-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 15px;
  margin-bottom: 20px;
}

.params-grid .form-group {
  margin-bottom: 0;
}

.sticky-note-pos-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
}

.sticky-note-pos-row label {
  margin-bottom: 0;
}
</style>
