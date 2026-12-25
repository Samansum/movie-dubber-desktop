<template>
  <tr
    class="srt-row"
    :class="{ 'is-active': isActive }"
    :data-entry-id="entry.id"
    :data-chunk-index="chunkIndex"
  >
    <!-- Number Column -->
    <td class="col-num">
      <span class="num-badge" @click="$emit('seek-video', entry.start)">
        {{ index + 1 }}
      </span>
    </td>

    <!-- Start Time -->
    <td class="col-time">
      <input
        ref="startInputRef"
        v-model="localStart"
        class="time-input"
        @blur="onTimeBlur"
        @change="onTimeChange"
        placeholder="00:00:00,000"
      />
    </td>

    <!-- End Time -->
    <td class="col-time">
      <input
        ref="endInputRef"
        v-model="localEnd"
        class="time-input"
        @blur="onTimeBlur"
        @change="onTimeChange"
        placeholder="00:00:00,000"
      />
    </td>

    <!-- Subtitle Text -->
    <td class="col-text">
      <textarea
        ref="textInputRef"
        v-model="localText"
        class="text-input"
        rows="2"
        @blur="onTextBlur"
        @change="onTextChange"
        placeholder="Enter translated subtitle text..."
      ></textarea>
    </td>

    <!-- Voice Profile ("Male" / "Female" or VoxCPM2 character) -->
    <td class="col-voice">
      <select
        ref="voiceSelectRef"
        v-model="localVoice"
        class="voice-select"
        @change="onVoiceChange"
        @blur="onVoiceBlur"
      >
        <template v-if="ttsEngine === 'voxcpm2'">
          <option v-if="!characterVoices || characterVoices.length === 0" value="" disabled>
            No characters
          </option>
          <option v-for="charFile in characterVoices" :key="charFile" :value="charFile">
            {{ charFile }}
          </option>
        </template>
        <template v-else>
          <option value="Male">Male</option>
          <option value="Female">Female</option>
        </template>
      </select>
    </td>

    <!-- Action Buttons -->
    <td class="col-actions">
      <!-- Reload / Regenerate Audio Icon -->
      <button
        class="btn btn-icon reload-btn"
        :disabled="entry.loading || !localText.trim()"
        :title="ttsEngine === 'voxcpm2' ? 'Regenerate Audio for this entry (VoxCPM2)' : 'Regenerate Audio for this entry (edge-tts)'"
        @click="$emit('regenerate-audio', entry)"
      >
        <RefreshCw :size="15" :class="{ spin: entry.loading }" />
      </button>

      <!-- Preview Audio Icon -->
      <button
        class="btn btn-icon play-btn"
        title="Preview Entry Audio"
        @click="previewAudio"
      >
        <Volume2 :size="15" />
      </button>

      <!-- Delete Entry -->
      <button
        class="btn btn-icon delete-btn"
        title="Delete Entry"
        @click="$emit('delete-entry', index)"
      >
        <Trash2 :size="14" />
      </button>
    </td>
  </tr>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { RefreshCw, Volume2, Trash2 } from 'lucide-vue-next'
import type { SrtEntry, TtsEngine } from '../types'
import { api } from '../api/client'
import { useProject } from '../composables/useProject'

const props = defineProps<{
  entry: SrtEntry
  index: number
  chunkIndex: number
  projectId: string
  isActive?: boolean
  ttsEngine?: TtsEngine
  characterVoices?: string[]
}>()

const emit = defineEmits<{
  (e: 'update-entry', entry: SrtEntry, immediate?: boolean): void
  (e: 'regenerate-audio', entry: SrtEntry): void
  (e: 'delete-entry', index: number): void
  (e: 'seek-video', start: string): void
}>()

function detectGenderFromText(text: string): 'Male' | 'Female' | null {
  if (!text) return null
  const match = text.match(/\[([MFmf])\]/)
  if (match) {
    return match[1].toUpperCase() === 'F' ? 'Female' : 'Male'
  }
  return null
}

function detectCharacterFromText(text: string, chars: string[] = []): string | null {
  if (!text) return null
  const genderTags = new Set(['m', 'f', 'male', 'female', 'my', 'fy', 'mm', 'fm', 'mo', 'fo', 'mb', 'fb'])
  const knownMap = new Map(chars.map(c => [c.toLowerCase(), c]))
  const regex = /\[([^\[\]]+)\]/g
  let m: RegExpExecArray | null
  while ((m = regex.exec(text)) !== null) {
    const raw = m[1].trim()
    if (!raw || genderTags.has(raw.toLowerCase())) continue
    const matched = knownMap.get(raw.toLowerCase())
    if (matched) return matched
    if (/\.(wav|mp3|flac|ogg|m4a|aac)$/i.test(raw)) return raw
  }
  return null
}

function resolveCurrentVoice(text: string, voiceProfile?: string): string {
  if (props.ttsEngine === 'voxcpm2') {
    const chars = props.characterVoices || []
    return detectCharacterFromText(text, chars) || chars[0] || ''
  }
  return detectGenderFromText(text) || voiceProfile || 'Male'
}

const localStart = ref(props.entry.start)
const localEnd = ref(props.entry.end)
const localText = ref(props.entry.text)
const localVoice = ref(resolveCurrentVoice(props.entry.text, props.entry.voice_profile))

const startInputRef = ref<HTMLInputElement | null>(null)
const endInputRef = ref<HTMLInputElement | null>(null)
const voiceSelectRef = ref<HTMLSelectElement | null>(null)
const textInputRef = ref<HTMLTextAreaElement | null>(null)

watch(() => props.entry, (newVal) => {
  const active = typeof document !== 'undefined' ? document.activeElement : null
  if (active !== startInputRef.value) {
    localStart.value = newVal.start
  }
  if (active !== endInputRef.value) {
    localEnd.value = newVal.end
  }
  if (active !== textInputRef.value) {
    localText.value = newVal.text
  }
  if (active !== voiceSelectRef.value) {
    localVoice.value = resolveCurrentVoice(newVal.text, newVal.voice_profile)
  }
}, { deep: true })

watch([() => props.ttsEngine, () => props.characterVoices], () => {
  localVoice.value = resolveCurrentVoice(localText.value, props.entry.voice_profile)
})

function srtToMs(srtTime: string): number {
  if (!srtTime) return 0
  const normalized = srtTime.trim().replace('.', ',')
  const parts = normalized.split(':')
  if (parts.length === 3) {
    const h = parseInt(parts[0], 10) || 0
    const m = parseInt(parts[1], 10) || 0
    const [sStr, msStr] = parts[2].split(',')
    const s = parseInt(sStr, 10) || 0
    const ms = parseInt((msStr || '0').padEnd(3, '0').slice(0, 3), 10) || 0
    return (h * 3600 + m * 60 + s) * 1000 + ms
  } else if (parts.length === 2) {
    const m = parseInt(parts[0], 10) || 0
    const [sStr, msStr] = parts[1].split(',')
    const s = parseInt(sStr, 10) || 0
    const ms = parseInt((msStr || '0').padEnd(3, '0').slice(0, 3), 10) || 0
    return (m * 60 + s) * 1000 + ms
  } else if (parts.length === 1) {
    const [sStr, msStr] = parts[0].split(',')
    const s = parseInt(sStr, 10) || 0
    const ms = parseInt((msStr || '0').padEnd(3, '0').slice(0, 3), 10) || 0
    return s * 1000 + ms
  }
  return 0
}

function msToSrt(ms: number): string {
  const h = Math.floor(ms / 3600000)
  ms %= 3600000
  const m = Math.floor(ms / 60000)
  ms %= 60000
  const s = Math.floor(ms / 1000)
  const rem = ms % 1000
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')},${String(rem).padStart(3, '0')}`
}

function onTimeBlur() {
  const startMs = srtToMs(localStart.value)
  const endMs = srtToMs(localEnd.value)
  localStart.value = msToSrt(startMs)
  localEnd.value = msToSrt(endMs)
  emit('update-entry', {
    ...props.entry,
    start: localStart.value,
    end: localEnd.value,
    start_ms: startMs,
    end_ms: endMs
  }, true)
}

function onTimeChange() {
  onTimeBlur()
}

function onVoiceChange() {
  if (props.ttsEngine === 'voxcpm2') {
    const selectedChar = localVoice.value
    if (!selectedChar) return

    let updatedText = localText.value || ''
    const existingChar = detectCharacterFromText(updatedText, props.characterVoices || [])
    if (existingChar) {
      const escaped = existingChar.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      updatedText = updatedText.replace(new RegExp(`\\[${escaped}\\]\\s*`, 'i'), '')
    }

    if (/^(\[[MFmf]\])\s*/.test(updatedText)) {
      updatedText = updatedText.replace(/^(\[[MFmf]\])\s*/, `$1 [${selectedChar}] `)
    } else {
      const genderTag = props.entry.voice_profile === 'Female' ? '[F]' : '[M]'
      updatedText = `${genderTag} [${selectedChar}] ${updatedText.trimStart()}`
    }
    localText.value = updatedText

    emit('update-entry', {
      ...props.entry,
      text: updatedText
    }, true)
    return
  }

  const tag = localVoice.value === 'Female' ? '[F]' : '[M]'
  let updatedText = localText.value || ''
  if (/^\[([MFmf])\]\s*/.test(updatedText)) {
    updatedText = updatedText.replace(/^\[([MFmf])\]\s*/, `${tag} `)
  } else {
    updatedText = `${tag} ${updatedText}`
  }
  localText.value = updatedText

  emit('update-entry', {
    ...props.entry,
    voice_profile: localVoice.value,
    text: updatedText
  }, true)
}

function onVoiceBlur() {
  onVoiceChange()
}

function onTextBlur() {
  if (props.ttsEngine === 'voxcpm2') {
    localVoice.value = resolveCurrentVoice(localText.value, props.entry.voice_profile)
    emit('update-entry', {
      ...props.entry,
      text: localText.value
    }, true)
    return
  }

  const detected = detectGenderFromText(localText.value)
  if (detected && detected !== localVoice.value) {
    localVoice.value = detected
  }
  emit('update-entry', {
    ...props.entry,
    text: localText.value,
    voice_profile: localVoice.value
  }, true)
}

function onTextChange() {
  onTextBlur()
}

function previewAudio() {
  const projPath = useProject().currentProject.value?.chunks?.[0]?.filepath
  let baseFolder = `D:/movies-dubber/${props.projectId}`
  if (projPath) {
    baseFolder = projPath.replace(/[\\/]chunks[\\/].*$/, '')
  }
  const ttsPath = `${baseFolder}/tts/chunk_${props.chunkIndex}_entry_${props.entry.id}.mp3`
  const audioUrl = api.getMediaStreamUrl(ttsPath)
  const audio = new Audio(audioUrl)
  audio.play().catch((err) => {
    console.warn('Could not play TTS audio directly (might need regeneration first):', err)
    emit('regenerate-audio', props.entry)
  })
}
</script>

<style scoped lang="scss">
.srt-row {
  border-bottom: 1px solid var(--border-light);
  transition: background 0.15s;

  &:hover {
    background: rgba(255, 255, 255, 0.02);
  }

  &.is-active {
    background: rgba(59, 130, 246, 0.14);
    box-shadow: inset 3px 0 0 var(--accent);

    .num-badge {
      background: var(--primary);
      color: #fff;
      border-color: var(--accent);
      font-weight: 700;
      box-shadow: 0 0 8px var(--primary-glow);
    }

    .time-input {
      border-color: rgba(59, 130, 246, 0.4);
    }
  }

  td {
    padding: 8px 10px;
    vertical-align: middle;
  }
}

.col-num {
  width: 44px;
  text-align: center;

  .num-badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 26px;
    height: 26px;
    border-radius: 4px;
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    font-size: 11px;
    font-family: var(--font-mono);
    color: var(--text-muted);
    cursor: pointer;

    &:hover {
      color: var(--accent);
      border-color: var(--accent);
    }
  }
}

.col-time {
  width: 115px;

  .time-input {
    width: 100%;
    background: rgba(20, 21, 24, 0.8);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    padding: 5px 6px;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--text-main);
    text-align: center;
    outline: none;

    &:focus {
      border-color: var(--primary);
    }
  }
}

.col-voice {
  width: 140px;

  .voice-select {
    width: 100%;
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    padding: 5px 6px;
    font-size: 12px;
    color: var(--text-main);
    outline: none;
    cursor: pointer;

    &:focus {
      border-color: var(--primary);
    }

    option {
      background: var(--bg-surface);
      color: var(--text-main);
    }
  }
}

.col-text {
  .text-input {
    width: 100%;
    background: rgba(20, 21, 24, 0.6);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    padding: 6px 8px;
    font-size: 13px;
    line-height: 1.4;
    color: var(--text-main);
    outline: none;
    resize: vertical;
    min-height: 48px;

    &:focus {
      border-color: var(--primary);
      background: rgba(20, 21, 24, 0.9);
    }
  }
}

.col-actions {
  width: 105px;
  white-space: nowrap;
  text-align: right;

  .reload-btn:hover {
    color: var(--accent);
  }

  .play-btn:hover {
    color: var(--success);
  }

  .delete-btn:hover {
    color: var(--danger);
  }
}
</style>
