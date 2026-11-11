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
            <option value="gemini-2.5-flash">gemini-2.5-flash (Fast & Recommended)</option>
            <option value="gemini-3.5-flash">gemini-3.5-flash</option>
            <option value="gemini-3.7-flash">gemini-3.7-flash</option>
            <option value="gemini-3.8-flash">gemini-3.8-flash</option>
            <option value="gemini-2.0-flash">gemini-2.0-flash (Balanced)</option>
            <option value="gemini-1.5-flash">gemini-1.5-flash</option>
            <option value="gemini-1.5-pro">gemini-1.5-pro (High Quality)</option>
          </select>
        </div>

        <!-- Target Dubbing Language (Select) -->
        <div class="form-group">
          <label class="form-label">Target Dubbing Language</label>
          <select
            v-model="settings.target_language"
            class="input-field select-field"
            @change="onLanguageChange"
          >
            <option v-for="lang in LANGUAGE_OPTIONS" :key="lang.code" :value="lang.code">
              {{ lang.name }}
            </option>
          </select>
          <span class="form-hint">Select the target language for AI transcription, translation, and neural dubbing.</span>
        </div>

        <!-- Edge-TTS Voices (Select) -->
        <div class="form-row">
          <div class="form-group flex-1">
            <label class="form-label">Default Male Voice (edge-tts)</label>
            <select v-model="settings.male_voice" class="input-field select-field font-mono">
              <option v-for="voice in MALE_VOICE_OPTIONS" :key="voice.id" :value="voice.id">
                {{ voice.label }}
              </option>
            </select>
          </div>

          <div class="form-group flex-1">
            <label class="form-label">Default Female Voice (edge-tts)</label>
            <select v-model="settings.female_voice" class="input-field select-field font-mono">
              <option v-for="voice in FEMALE_VOICE_OPTIONS" :key="voice.id" :value="voice.id">
                {{ voice.label }}
              </option>
            </select>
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

interface LanguageOption {
  code: string
  name: string
  defaultMale: string
  defaultFemale: string
}

const LANGUAGE_OPTIONS: LanguageOption[] = [
  { code: 'kh', name: '🇰🇭 Khmer (ភាសាខ្មែរ)', defaultMale: 'km-KH-PisethNeural', defaultFemale: 'km-KH-SreyMomNeural' },
  { code: 'vi', name: '🇻🇳 Vietnamese (Tiếng Việt)', defaultMale: 'vi-VN-NamMinhNeural', defaultFemale: 'vi-VN-HoaiMyNeural' },
  { code: 'th', name: '🇹🇭 Thai (ไทย)', defaultMale: 'th-TH-NiwatNeural', defaultFemale: 'th-TH-PremwadeeNeural' },
  { code: 'tl', name: '🇵🇭 Filipino (Tagalog)', defaultMale: 'fil-PH-AngeloNeural', defaultFemale: 'fil-PH-BlessicaNeural' },
  { code: 'id', name: '🇮🇩 Indonesian (Bahasa)', defaultMale: 'id-ID-ArdiNeural', defaultFemale: 'id-ID-GadisNeural' },
  { code: 'ms', name: '🇲🇾 Malay (Melayu)', defaultMale: 'ms-MY-OsmanNeural', defaultFemale: 'ms-MY-YasminNeural' },
  { code: 'en', name: '🇺🇸 English (US)', defaultMale: 'en-US-GuyNeural', defaultFemale: 'en-US-JennyNeural' },
]

const MALE_VOICE_OPTIONS = [
  { id: 'km-KH-PisethNeural', label: 'Khmer - Piseth (km-KH-PisethNeural)' },
  { id: 'vi-VN-NamMinhNeural', label: 'Vietnamese - Nam Minh (vi-VN-NamMinhNeural)' },
  { id: 'th-TH-NiwatNeural', label: 'Thai - Niwat (th-TH-NiwatNeural)' },
  { id: 'fil-PH-AngeloNeural', label: 'Filipino - Angelo (fil-PH-AngeloNeural)' },
  { id: 'id-ID-ArdiNeural', label: 'Indonesian - Ardi (id-ID-ArdiNeural)' },
  { id: 'ms-MY-OsmanNeural', label: 'Malay - Osman (ms-MY-OsmanNeural)' },
  { id: 'en-US-GuyNeural', label: 'English - Guy (en-US-GuyNeural)' },
  { id: 'en-US-AndrewNeural', label: 'English - Andrew (en-US-AndrewNeural)' },
  { id: 'en-US-BrianNeural', label: 'English - Brian (en-US-BrianNeural)' },
  { id: 'en-US-ChristopherNeural', label: 'English - Christopher (en-US-ChristopherNeural)' },
  { id: 'en-US-EricNeural', label: 'English - Eric (en-US-EricNeural)' },
]

const FEMALE_VOICE_OPTIONS = [
  { id: 'km-KH-SreyMomNeural', label: 'Khmer - Srey Mom (km-KH-SreyMomNeural)' },
  { id: 'vi-VN-HoaiMyNeural', label: 'Vietnamese - Hoai My (vi-VN-HoaiMyNeural)' },
  { id: 'th-TH-PremwadeeNeural', label: 'Thai - Premwadee (th-TH-PremwadeeNeural)' },
  { id: 'fil-PH-BlessicaNeural', label: 'Filipino - Blessica (fil-PH-BlessicaNeural)' },
  { id: 'id-ID-GadisNeural', label: 'Indonesian - Gadis (id-ID-GadisNeural)' },
  { id: 'ms-MY-YasminNeural', label: 'Malay - Yasmin (ms-MY-YasminNeural)' },
  { id: 'en-US-JennyNeural', label: 'English - Jenny (en-US-JennyNeural)' },
  { id: 'en-US-AriaNeural', label: 'English - Aria (en-US-AriaNeural)' },
  { id: 'en-US-AnaNeural', label: 'English - Ana (en-US-AnaNeural)' },
  { id: 'en-US-MichelleNeural', label: 'English - Michelle (en-US-MichelleNeural)' },
]

function normalizeLangCode(val: string): string {
  const lower = (val || '').toLowerCase().trim()
  if (lower === 'kh' || lower.includes('khmer') || lower === 'km') return 'kh'
  if (lower === 'vi' || lower.includes('vietnam')) return 'vi'
  if (lower === 'th' || lower.includes('thai')) return 'th'
  if (lower === 'tl' || lower.includes('filipino') || lower.includes('tagalog')) return 'tl'
  if (lower === 'id' || lower.includes('indonesia')) return 'id'
  if (lower === 'ms' || lower.includes('malay')) return 'ms'
  if (lower === 'en' || lower.includes('english')) return 'en'
  return 'kh'
}

function onLanguageChange() {
  const selected = LANGUAGE_OPTIONS.find(l => l.code === settings.value.target_language)
  if (selected) {
    settings.value.male_voice = selected.defaultMale
    settings.value.female_voice = selected.defaultFemale
  }
}

const settings = ref<AppSettings>({
  base_dir: 'D:/movies-dubber',
  gemini_api_key: '',
  gemini_model: 'gemini-2.5-flash',
  target_language: 'kh',
  male_voice: 'km-KH-PisethNeural',
  female_voice: 'km-KH-SreyMomNeural',
  chunk_target_seconds: 420
})

onMounted(async () => {
  try {
    const loaded = await api.getSettings()
    if (loaded) {
      loaded.target_language = normalizeLangCode(loaded.target_language)
      // If voices are empty or match old defaults when switching to Khmer
      const langMatch = LANGUAGE_OPTIONS.find(l => l.code === loaded.target_language)
      if (langMatch) {
        if (!loaded.male_voice || loaded.male_voice.includes('en-US') && loaded.target_language !== 'en') {
          loaded.male_voice = langMatch.defaultMale
        }
        if (!loaded.female_voice || loaded.female_voice.includes('en-US') && loaded.target_language !== 'en') {
          loaded.female_voice = langMatch.defaultFemale
        }
      }
      settings.value = loaded
    }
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
  max-width: 580px;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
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
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow-y: auto;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;

  &.flex-1 {
    flex: 1;
  }
}

.form-row {
  display: flex;
  gap: 14px;
}

.form-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;

  .required {
    color: var(--danger);
  }
}

.form-hint {
  font-size: 11px;
  color: var(--text-dim);
  line-height: 1.4;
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
  }
}

.select-field {
  appearance: none;
  background-image: url("data:image/svg+xml;charset=UTF-8,%3csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%2394a3b8' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3e%3cpolyline points='6 9 12 15 18 9'%3e%3c/polyline%3e%3c/svg%3e");
  background-repeat: no-repeat;
  background-position: right 10px center;
  background-size: 14px;
  padding-right: 32px;
  cursor: pointer;

  option {
    background: #0f172a;
    color: #f8fafc;
    padding: 8px;
  }
}

.modal-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 14px 20px;
  border-top: 1px solid var(--border-color);
  background: rgba(15, 23, 42, 0.4);
}
</style>
