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
        <!-- Gemini API Keys -->
        <div class="form-group">
          <div class="form-group-header">
            <label class="form-label mb-0">
              Gemini API Keys ({{ apiKeys.length }})
              <span class="required">*</span>
            </label>
            <button
              type="button"
              class="btn-add-key"
              @click="addApiKey"
              title="Add another Gemini API key for automatic rotation on rate limits"
            >
              <Plus :size="13" />
              <span>Add Key</span>
            </button>
          </div>

          <div class="api-keys-list">
            <div
              v-for="(_, index) in apiKeys"
              :key="index"
              class="api-key-row"
            >
              <div class="input-with-action key-input-wrapper">
                <input
                  v-model="apiKeys[index]"
                  :type="showKeyMap[index] ? 'text' : 'password'"
                  class="input-field font-mono"
                  :placeholder="`Key #${index + 1} (AIzaSy...)`"
                />
                <button
                  type="button"
                  class="btn btn-icon eye-btn"
                  @click="toggleKeyVisibility(index)"
                  :title="showKeyMap[index] ? 'Hide Key' : 'Show Key'"
                >
                  <EyeOff v-if="showKeyMap[index]" :size="15" />
                  <Eye v-else :size="15" />
                </button>
              </div>

              <button
                v-if="apiKeys.length > 1"
                type="button"
                class="btn btn-icon remove-key-btn"
                @click="removeApiKey(index)"
                title="Remove this API key"
              >
                <Trash2 :size="15" />
              </button>
            </div>
          </div>
          <span class="form-hint">Add multiple keys to automatically rotate when hitting rate limits (429 / quota exceeded).</span>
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
            <label class="form-label">Default Male Voice</label>
            <select
              v-model="settings.male_voice"
              class="input-field select-field font-mono voice-select"
              :title="settings.male_voice"
            >
              <optgroup :label="`${selectedLang.shortName} Voices`">
                <option
                  v-for="voice in currentMaleVoices"
                  :key="voice.id"
                  :value="voice.id"
                  :title="voice.id"
                >
                  {{ truncateText(voice.label, 24) }}
                </option>
              </optgroup>
              <optgroup v-if="otherMaleVoices.length > 0" label="Other Languages">
                <option
                  v-for="voice in otherMaleVoices"
                  :key="voice.id"
                  :value="voice.id"
                  :title="voice.id"
                >
                  {{ truncateText(voice.label, 24) }}
                </option>
              </optgroup>
            </select>
          </div>

          <div class="form-group flex-1">
            <label class="form-label">Default Female Voice</label>
            <select
              v-model="settings.female_voice"
              class="input-field select-field font-mono voice-select"
              :title="settings.female_voice"
            >
              <optgroup :label="`${selectedLang.shortName} Voices`">
                <option
                  v-for="voice in currentFemaleVoices"
                  :key="voice.id"
                  :value="voice.id"
                  :title="voice.id"
                >
                  {{ truncateText(voice.label, 24) }}
                </option>
              </optgroup>
              <optgroup v-if="otherFemaleVoices.length > 0" label="Other Languages">
                <option
                  v-for="voice in otherFemaleVoices"
                  :key="voice.id"
                  :value="voice.id"
                  :title="voice.id"
                >
                  {{ truncateText(voice.label, 24) }}
                </option>
              </optgroup>
            </select>
          </div>
        </div>

        <!-- Chunk Length (Minutes) -->
        <div class="form-group">
          <label class="form-label">Chunk Length (Minutes)</label>
          <div class="input-with-unit">
            <input
              v-model.number="chunkLengthMinutes"
              type="number"
              min="1"
              max="60"
              step="1"
              class="input-field"
              placeholder="7"
            />
            <span class="input-unit">min</span>
          </div>
          <span class="form-hint">Target duration per chunk when creating a new project (default: 7 minutes).</span>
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

        <!-- SRT Group UI Columns -->
        <div class="form-group">
          <label class="form-label">SRT Group UI</label>
          <label class="toggle-row">
            <input
              v-model="settings.show_srt_time_columns"
              type="checkbox"
              class="toggle-checkbox"
            />
            <span class="toggle-switch">
              <span class="toggle-thumb"></span>
            </span>
            <span class="toggle-label">Show Start / End columns</span>
          </label>
          <span class="form-hint">Display the Start and End timestamp columns in each SRT group table (hidden by default).</span>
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
import { ref, computed, watch, onMounted } from 'vue'
import {
  Settings,
  X,
  Eye,
  EyeOff,
  Check,
  Plus,
  Trash2
} from 'lucide-vue-next'
import { useSettings } from '../composables/useSettings'
import type { AppSettings } from '../types'

const { loadSettings, saveSettings } = useSettings()

const emit = defineEmits(['close'])

const isSaving = ref(false)
const apiKeys = ref<string[]>([''])
const showKeyMap = ref<Record<number, boolean>>({})
const chunkLengthMinutes = ref<number>(7)

function addApiKey() {
  apiKeys.value.push('')
  showKeyMap.value[apiKeys.value.length - 1] = false
}

function removeApiKey(index: number) {
  if (apiKeys.value.length > 1) {
    apiKeys.value.splice(index, 1)
    const newMap: Record<number, boolean> = {}
    apiKeys.value.forEach((_, i) => {
      newMap[i] = !!showKeyMap.value[i >= index ? i + 1 : i]
    })
    showKeyMap.value = newMap
  } else {
    apiKeys.value[0] = ''
  }
}

function toggleKeyVisibility(index: number) {
  showKeyMap.value[index] = !showKeyMap.value[index]
}

interface LanguageOption {
  code: string
  name: string
  shortName: string
  defaultMale: string
  defaultFemale: string
}

interface VoiceOption {
  id: string
  label: string
  lang: string
}

const LANGUAGE_OPTIONS: LanguageOption[] = [
  { code: 'kh', name: '🇰🇭 Khmer (ភាសាខ្មែរ)', shortName: 'Khmer', defaultMale: 'km-KH-PisethNeural', defaultFemale: 'km-KH-SreyMomNeural' },
  { code: 'vi', name: '🇻🇳 Vietnamese (Tiếng Việt)', shortName: 'Vietnamese', defaultMale: 'vi-VN-NamMinhNeural', defaultFemale: 'vi-VN-HoaiMyNeural' },
  { code: 'th', name: '🇹🇭 Thai (ไทย)', shortName: 'Thai', defaultMale: 'th-TH-NiwatNeural', defaultFemale: 'th-TH-PremwadeeNeural' },
  { code: 'tl', name: '🇵🇭 Filipino (Tagalog)', shortName: 'Filipino', defaultMale: 'fil-PH-AngeloNeural', defaultFemale: 'fil-PH-BlessicaNeural' },
  { code: 'id', name: '🇮🇩 Indonesian (Bahasa)', shortName: 'Indonesian', defaultMale: 'id-ID-ArdiNeural', defaultFemale: 'id-ID-GadisNeural' },
  { code: 'ms', name: '🇲🇾 Malay (Melayu)', shortName: 'Malay', defaultMale: 'ms-MY-OsmanNeural', defaultFemale: 'ms-MY-YasminNeural' },
  { code: 'en', name: '🇺🇸 English (US)', shortName: 'English', defaultMale: 'en-US-GuyNeural', defaultFemale: 'en-US-JennyNeural' },
]

const MALE_VOICE_OPTIONS: VoiceOption[] = [
  { id: 'km-KH-PisethNeural', label: 'Khmer - Piseth (km-KH)', lang: 'kh' },
  { id: 'vi-VN-NamMinhNeural', label: 'Vietnamese - Nam Minh (vi-VN)', lang: 'vi' },
  { id: 'th-TH-NiwatNeural', label: 'Thai - Niwat (th-TH)', lang: 'th' },
  { id: 'fil-PH-AngeloNeural', label: 'Filipino - Angelo (fil-PH)', lang: 'tl' },
  { id: 'id-ID-ArdiNeural', label: 'Indonesian - Ardi (id-ID)', lang: 'id' },
  { id: 'ms-MY-OsmanNeural', label: 'Malay - Osman (ms-MY)', lang: 'ms' },
  { id: 'en-US-GuyNeural', label: 'English - Guy (en-US)', lang: 'en' },
  { id: 'en-US-AndrewNeural', label: 'English - Andrew (en-US)', lang: 'en' },
  { id: 'en-US-BrianNeural', label: 'English - Brian (en-US)', lang: 'en' },
  { id: 'en-US-ChristopherNeural', label: 'English - Christopher (en-US)', lang: 'en' },
  { id: 'en-US-EricNeural', label: 'English - Eric (en-US)', lang: 'en' },
]

const FEMALE_VOICE_OPTIONS: VoiceOption[] = [
  { id: 'km-KH-SreyMomNeural', label: 'Khmer - Srey Mom (km-KH)', lang: 'kh' },
  { id: 'vi-VN-HoaiMyNeural', label: 'Vietnamese - Hoai My (vi-VN)', lang: 'vi' },
  { id: 'th-TH-PremwadeeNeural', label: 'Thai - Premwadee (th-TH)', lang: 'th' },
  { id: 'fil-PH-BlessicaNeural', label: 'Filipino - Blessica (fil-PH)', lang: 'tl' },
  { id: 'id-ID-GadisNeural', label: 'Indonesian - Gadis (id-ID)', lang: 'id' },
  { id: 'ms-MY-YasminNeural', label: 'Malay - Yasmin (ms-MY)', lang: 'ms' },
  { id: 'en-US-JennyNeural', label: 'English - Jenny (en-US)', lang: 'en' },
  { id: 'en-US-AriaNeural', label: 'English - Aria (en-US)', lang: 'en' },
  { id: 'en-US-AnaNeural', label: 'English - Ana (en-US)', lang: 'en' },
  { id: 'en-US-MichelleNeural', label: 'English - Michelle (en-US)', lang: 'en' },
]

function truncateText(str: string, maxLen: number = 24): string {
  if (!str) return ''
  return str.length > maxLen ? str.slice(0, maxLen - 1) + '…' : str
}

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

const settings = ref<AppSettings>({
  base_dir: 'D:/movies-dubber',
  gemini_api_key: '',
  gemini_model: 'gemini-2.5-flash',
  target_language: 'kh',
  male_voice: 'km-KH-PisethNeural',
  female_voice: 'km-KH-SreyMomNeural',
  chunk_target_seconds: 420,
  show_srt_time_columns: false
})

const selectedLang = computed(() => {
  const code = normalizeLangCode(settings.value.target_language)
  return LANGUAGE_OPTIONS.find(l => l.code === code) || LANGUAGE_OPTIONS[0]
})

const currentMaleVoices = computed(() => {
  return MALE_VOICE_OPTIONS.filter(v => v.lang === selectedLang.value.code)
})

const otherMaleVoices = computed(() => {
  return MALE_VOICE_OPTIONS.filter(v => v.lang !== selectedLang.value.code)
})

const currentFemaleVoices = computed(() => {
  return FEMALE_VOICE_OPTIONS.filter(v => v.lang === selectedLang.value.code)
})

const otherFemaleVoices = computed(() => {
  return FEMALE_VOICE_OPTIONS.filter(v => v.lang !== selectedLang.value.code)
})

function applyDefaultVoicesForLang(langCode: string) {
  const normalized = normalizeLangCode(langCode)
  const langMatch = LANGUAGE_OPTIONS.find(l => l.code === normalized)
  if (langMatch) {
    settings.value.male_voice = langMatch.defaultMale
    settings.value.female_voice = langMatch.defaultFemale
  }
}

function onLanguageChange(event?: Event) {
  const target = event?.target as HTMLSelectElement | null
  const code = normalizeLangCode(target?.value || settings.value.target_language)
  settings.value.target_language = code
  applyDefaultVoicesForLang(code)
}

watch(() => settings.value.target_language, (newLang) => {
  applyDefaultVoicesForLang(newLang)
})

onMounted(async () => {
  try {
    const loaded = await loadSettings()
    if (loaded) {
      if (Array.isArray(loaded.gemini_api_keys) && loaded.gemini_api_keys.length > 0) {
        apiKeys.value = [...loaded.gemini_api_keys]
      } else if (loaded.gemini_api_key) {
        apiKeys.value = [loaded.gemini_api_key]
      } else {
        apiKeys.value = ['']
      }

      loaded.target_language = normalizeLangCode(loaded.target_language)
      const langMatch = LANGUAGE_OPTIONS.find(l => l.code === loaded.target_language)
      if (langMatch) {
        const validMale = MALE_VOICE_OPTIONS.some(v => v.id === loaded.male_voice)
        const validFemale = FEMALE_VOICE_OPTIONS.some(v => v.id === loaded.female_voice)
        if (!loaded.male_voice || !validMale) {
          loaded.male_voice = langMatch.defaultMale
        }
        if (!loaded.female_voice || !validFemale) {
          loaded.female_voice = langMatch.defaultFemale
        }
      }
      loaded.show_srt_time_columns = Boolean(loaded.show_srt_time_columns)
      settings.value = loaded
      const secs = Number(loaded.chunk_target_seconds) || 420
      chunkLengthMinutes.value = Math.min(60, Math.max(1, Number((secs / 60).toFixed(1))))
    }
  } catch (err) {
    console.warn('Could not load settings:', err)
  }
})

async function save() {
  isSaving.value = true
  try {
    const validKeys = apiKeys.value.map(k => k.trim()).filter(Boolean)
    settings.value.gemini_api_keys = validKeys
    settings.value.gemini_api_key = validKeys.length > 0 ? validKeys[0] : ''
    const validMinutes = Math.min(60, Math.max(1, Number(chunkLengthMinutes.value) || 7))
    chunkLengthMinutes.value = validMinutes
    settings.value.chunk_target_seconds = Math.round(validMinutes * 60)
    settings.value.show_srt_time_columns = Boolean(settings.value.show_srt_time_columns)
    await saveSettings(settings.value)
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
  width: 100%;
  overflow-x: hidden;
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
  overflow-x: hidden;
  width: 100%;
  box-sizing: border-box;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;

  &.flex-1 {
    flex: 1 1 0px;
    min-width: 0;
    max-width: calc(50% - 7px);
    overflow: hidden;
    box-sizing: border-box;
  }
}

.form-row {
  display: flex;
  gap: 14px;
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}

.form-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}

.mb-0 {
  margin-bottom: 0 !important;
}

.btn-add-key {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  font-size: 11px;
  font-weight: 500;
  border-radius: 4px;
  background: rgba(59, 130, 246, 0.12);
  color: #60a5fa;
  border: 1px solid rgba(59, 130, 246, 0.3);
  cursor: pointer;
  transition: all 0.15s ease;

  &:hover {
    background: rgba(59, 130, 246, 0.25);
    border-color: #60a5fa;
    color: #ffffff;
  }
}

.api-keys-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 180px;
  overflow-y: auto;
  overflow-x: hidden;
  width: 100%;
  box-sizing: border-box;
  padding-right: 2px;
}

.api-key-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}

.key-input-wrapper {
  flex: 1 1 0px;
  min-width: 0;
  width: 100%;
  box-sizing: border-box;
}

.remove-key-btn {
  flex-shrink: 0;
  color: #ef4444;
  opacity: 0.75;
  padding: 6px;
  border-radius: 4px;
  transition: all 0.15s ease;

  &:hover {
    opacity: 1;
    background: rgba(239, 68, 68, 0.15);
    color: #f87171;
  }
}

.form-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;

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

.input-with-unit {
  position: relative;
  display: flex;
  align-items: center;

  .input-field {
    width: 100%;
    padding-right: 44px;
  }

  .input-unit {
    position: absolute;
    right: 12px;
    font-size: 12px;
    color: var(--text-dim);
    pointer-events: none;
  }
}

.select-field {
  appearance: none;
  background-image: url("data:image/svg+xml;charset=UTF-8,%3csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%2394a3b8' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3e%3cpolyline points='6 9 12 15 18 9'%3e%3c/polyline%3e%3c/svg%3e");
  background-repeat: no-repeat;
  background-position: right 10px center;
  background-size: 14px;
  padding-right: 28px;
  cursor: pointer;
  width: 100%;
  max-width: 100%;
  min-width: 0;
  box-sizing: border-box;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;

  option, optgroup {
    background: #141518;
    color: #f3f4f6;
    padding: 8px;
    max-width: 100%;
  }
}

.voice-select {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  box-sizing: border-box;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.toggle-row {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  user-select: none;
  padding: 6px 0;
  width: fit-content;

  .toggle-checkbox {
    position: absolute;
    opacity: 0;
    width: 0;
    height: 0;
  }

  .toggle-switch {
    position: relative;
    display: inline-flex;
    align-items: center;
    width: 36px;
    height: 20px;
    border-radius: 999px;
    background: rgba(148, 163, 184, 0.25);
    border: 1px solid var(--border-color);
    transition: all 0.18s ease;
    flex-shrink: 0;
  }

  .toggle-thumb {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: #cbd5e1;
    transform: translateX(2px);
    transition: transform 0.18s ease, background 0.18s ease;
  }

  .toggle-checkbox:checked + .toggle-switch {
    background: rgba(59, 130, 246, 0.35);
    border-color: var(--primary);

    .toggle-thumb {
      transform: translateX(18px);
      background: #ffffff;
    }
  }

  .toggle-label {
    font-size: 13px;
    color: var(--text-main);
  }
}

.modal-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 14px 20px;
  border-top: 1px solid var(--border-color);
  background: rgba(20, 21, 24, 0.5);
}
</style>
