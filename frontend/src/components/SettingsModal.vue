<template>
  <div class="modal-overlay" @click.self="$emit('close')">
    <div class="modal-content settings-modal">
      <div class="modal-header">
        <div class="header-title">
          <Settings :size="20" class="modal-icon" />
          <h3>Settings</h3>
        </div>
        <button class="btn btn-icon" @click="$emit('close')">
          <X :size="18" />
        </button>
      </div>

      <div class="modal-body">
        <!-- Gemini API Key -->
        <div class="form-group">
          <label class="form-label">
            Gemini API Key
            <span class="required">*</span>
          </label>
          <div class="input-with-action">
            <input
              v-model="settings.gemini_api_key"
              :type="showApiKey ? 'text' : 'password'"
              class="input-field"
              placeholder="AIzaSy..."
            />
            <button class="btn btn-icon eye-btn" @click="showApiKey = !showApiKey">
              <EyeOff v-if="showApiKey" :size="16" />
              <Eye v-else :size="16" />
            </button>
          </div>
          <span class="form-hint">Used to transcribe audio chunks and translate subtitles.</span>
        </div>

        <!-- Gemini Model Selection -->
        <div class="form-group">
          <label class="form-label">Gemini Model</label>
          <select v-model="settings.gemini_model" class="input-field select-field">
            <option value="gemini-2.5-flash">gemini-2.5-flash (Fast & Accurate)</option>
            <option value="gemini-2.0-flash">gemini-2.0-flash (Balanced)</option>
            <option value="gemini-1.5-flash">gemini-1.5-flash</option>
            <option value="gemini-1.5-pro">gemini-1.5-pro (High Quality)</option>
          </select>
        </div>

        <!-- Target Language -->
        <div class="form-group">
          <label class="form-label">Target Dubbing Language</label>
          <input
            v-model="settings.target_language"
            class="input-field"
            placeholder="English"
          />
          <span class="form-hint">Language for translated subtitles and speech synthesis (e.g. English, Spanish, Vietnamese).</span>
        </div>

        <!-- Edge-TTS Voices -->
        <div class="form-row">
          <div class="form-group flex-1">
            <label class="form-label">Default Male Voice (edge-tts)</label>
            <input
              v-model="settings.male_voice"
              class="input-field font-mono"
              placeholder="en-US-GuyNeural"
            />
          </div>

          <div class="form-group flex-1">
            <label class="form-label">Default Female Voice (edge-tts)</label>
            <input
              v-model="settings.female_voice"
              class="input-field font-mono"
              placeholder="en-US-JennyNeural"
            />
          </div>
        </div>

        <!-- Base Storage Directory -->
        <div class="form-group">
          <label class="form-label">Projects Storage Directory</label>
          <input
            v-model="settings.base_dir"
            class="input-field font-mono"
            placeholder="D:/movies-dubber"
          />
          <span class="form-hint">All projects, chunks, SRTs, and audios are organized under this directory.</span>
        </div>
      </div>

      <div class="modal-footer">
        <button class="btn btn-secondary" @click="$emit('close')">Cancel</button>
        <button class="btn btn-primary" :disabled="isSaving" @click="save">
          <Check :size="16" />
          <span>{{ isSaving ? 'Saving...' : 'Save Settings' }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import {
  Settings,
  X,
  Eye,
  EyeOff,
  Check
} from 'lucide-vue-next'
import { api } from '../api/client'
import type { AppSettings } from '../types'

const emit = defineEmits(['close'])

const showApiKey = ref(false)
const isSaving = ref(false)

const settings = ref<AppSettings>({
  base_dir: 'D:/movies-dubber',
  gemini_api_key: '',
  gemini_model: 'gemini-2.5-flash',
  target_language: 'English',
  male_voice: 'en-US-GuyNeural',
  female_voice: 'en-US-JennyNeural',
  chunk_target_seconds: 420
})

onMounted(async () => {
  try {
    const loaded = await api.getSettings()
    settings.value = loaded
  } catch (err) {
    console.warn('Could not load settings:', err)
  }
})

async function save() {
  isSaving.value = true
  try {
    await api.updateSettings(settings.value)
    emit('close')
  } catch (err: any) {
    alert(`Failed to save settings: ${err.message}`)
  } finally {
    isSaving.value = false
  }
}
</script>

<style scoped lang="scss">
.settings-modal {
  max-width: 540px;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px;
  border-bottom: 1px solid var(--border-color);

  .header-title {
    display: flex;
    align-items: center;
    gap: 10px;

    .modal-icon {
      color: var(--primary);
    }

    h3 {
      font-size: 16px;
      font-weight: 600;
    }
  }
}

.modal-body {
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;

  &.flex-1 {
    flex: 1;
  }

  .form-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-muted);

    .required {
      color: var(--danger);
      margin-left: 2px;
    }
  }

  .form-hint {
    font-size: 11px;
    color: var(--text-dim);
  }

  .select-field {
    cursor: pointer;
  }

  .font-mono {
    font-family: var(--font-mono);
    font-size: 12px;
  }
}

.form-row {
  display: flex;
  gap: 12px;
}

.input-with-action {
  position: relative;
  display: flex;
  align-items: center;

  .input-field {
    width: 100%;
    padding-right: 36px;
  }

  .eye-btn {
    position: absolute;
    right: 4px;
    color: var(--text-dim);

    &:hover {
      color: var(--text-main);
    }
  }
}

.modal-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 12px 18px;
  border-top: 1px solid var(--border-color);
  background: rgba(15, 23, 42, 0.4);
}
</style>
