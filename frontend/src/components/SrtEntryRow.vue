<template>
  <tr
    class="srt-row"
    :class="{ 'is-active': isActive, 'is-just-split': isJustSplit }"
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
    <td v-if="showTimeColumns" class="col-time">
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
    <td v-if="showTimeColumns" class="col-time">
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
        @click="updateCursorPos"
        @keyup="updateCursorPos"
        @select="updateCursorPos"
        @keydown.alt.s.prevent="onSplitClick"
        placeholder="Enter translated subtitle text (add \ where you want to split)..."
      ></textarea>
    </td>

    <!-- Voice Profile (Edge Male/Female or Voice cloning character) -->
    <td class="col-voice">
      <select
        ref="voiceSelectRef"
        v-model="localVoice"
        class="voice-select"
        @change="onVoiceChange"
        @blur="onVoiceBlur"
      >
        <optgroup label="Edge">
          <option value="Male">Male</option>
          <option value="Female">Female</option>
        </optgroup>
        <optgroup v-if="characterVoices && characterVoices.length > 0" label="Voice cloning">
          <option v-for="charFile in characterVoices" :key="charFile" :value="charFile">
            {{ stripExtension(charFile) }}
          </option>
        </optgroup>
      </select>
    </td>

    <!-- Voice Effect -->
    <td class="col-effect">
      <select
        ref="effectSelectRef"
        v-model="localEffect"
        class="effect-select"
        :title="getVoiceEffectDescription(localEffect)"
        @change="onEffectChange"
        @blur="onEffectBlur"
      >
        <optgroup label="Character">
          <option
            v-for="fx in VOICE_EFFECTS.character"
            :key="fx.id"
            :value="fx.id"
            :title="fx.description"
          >
            {{ fx.label }}
          </option>
        </optgroup>
        <optgroup label="Environment">
          <option
            v-for="fx in VOICE_EFFECTS.environment"
            :key="fx.id"
            :value="fx.id"
            :title="fx.description"
          >
            {{ fx.label }}
          </option>
        </optgroup>
      </select>
    </td>

    <!-- Action Buttons -->
    <td class="col-actions">
      <!-- Split Entry -->
      <button
        class="btn btn-icon split-btn"
        :disabled="!canSplit"
        title="Split entry into two (splits at '\', text cursor, or midpoint; Alt+S)"
        @mousedown.prevent
        @click="onSplitClick"
      >
        <Scissors :size="14" />
      </button>

      <!-- Merge with Previous Entry -->
      <button
        v-if="index > 0"
        class="btn btn-icon merge-btn"
        title="Merge with previous entry"
        @click="$emit('merge-with-prev', index)"
      >
        <ArrowUpToLine :size="14" />
      </button>

      <!-- Reload / Regenerate Audio Icon -->
      <button
        class="btn btn-icon reload-btn"
        :disabled="entry.loading || !localText.trim()"
        title="Regenerate Audio for this entry"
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
import { computed, ref, watch } from 'vue'
import { RefreshCw, Volume2, Trash2, Scissors, ArrowUpToLine } from 'lucide-vue-next'
import type { SrtEntry } from '../types'
import { api } from '../api/client'
import {
  VOICE_EFFECTS,
  VALID_VOICE_EFFECT_IDS,
  getVoiceEffectDescription
} from '../constants/voiceEffects'

const props = defineProps<{
  entry: SrtEntry
  index: number
  chunkIndex: number
  projectId: string
  isActive?: boolean
  isJustSplit?: boolean
  characterVoices?: string[]
  showTimeColumns?: boolean
}>()

export interface SplitEntryPayload {
  index: number
  part1Text: string
  part1Voice: string
  part1Effect: string
  part2Text: string
  part2Voice: string
  part2Effect: string
}

const emit = defineEmits<{
  (e: 'update-entry', entry: SrtEntry, immediate?: boolean): void
  (e: 'split-entry', payload: SplitEntryPayload): void
  (e: 'merge-with-prev', index: number): void
  (e: 'regenerate-audio', entry: SrtEntry): void
  (e: 'delete-entry', index: number): void
  (e: 'seek-video', start: string): void
}>()

function stripExtension(filename: string): string {
  return filename.replace(/\.[^/.]+$/, '')
}

function detectGenderFromText(text: string): 'Male' | 'Female' | null {
  if (!text) return null
  const match = text.match(/\[([MFmf\?])\]/)
  if (match) {
    return match[1].toUpperCase() === 'F' ? 'Female' : 'Male'
  }
  return null
}

function detectCharacterFromText(text: string, chars: string[] = []): string | null {
  if (!text) return null
  const genderTags = new Set(['m', 'f', 'male', 'female', 'my', 'fy', 'mm', 'fm', 'mo', 'fo', 'mb', 'fb', '?'])
  const knownMap = new Map(chars.map(c => [c.toLowerCase(), c]))
  const regex = /\[([^\[\]]+)\]/g
  let m: RegExpExecArray | null
  while ((m = regex.exec(text)) !== null) {
    const raw = m[1].trim()
    if (!raw || genderTags.has(raw.toLowerCase()) || VALID_VOICE_EFFECT_IDS.has(raw.toLowerCase())) continue
    const matched = knownMap.get(raw.toLowerCase())
    if (matched) return matched
    if (/\.(wav|mp3|flac|ogg|m4a|aac)$/i.test(raw)) return raw
  }
  return null
}

function resolveCurrentVoice(text: string, voiceProfile?: string): string {
  const chars = props.characterVoices || []
  const charTag = detectCharacterFromText(text, chars)
  if (charTag) return charTag

  const gender = detectGenderFromText(text)
  if (gender) return gender

  if (voiceProfile) {
    const matched = chars.find(c => c.toLowerCase() === voiceProfile.toLowerCase())
    if (matched) return matched
  }
  return voiceProfile === 'Female' ? 'Female' : 'Male'
}

function detectEffectFromText(text: string): string | null {
  if (!text) return null
  const regex = /\[([^\[\]]+)\]/g
  let m: RegExpExecArray | null
  while ((m = regex.exec(text)) !== null) {
    const raw = m[1].trim().toLowerCase()
    if (raw && raw !== 'none' && VALID_VOICE_EFFECT_IDS.has(raw)) {
      return raw
    }
  }
  return null
}

function resolveCurrentEffect(text: string, voiceEffect?: string): string {
  const fromText = detectEffectFromText(text)
  if (fromText) return fromText
  if (voiceEffect && VALID_VOICE_EFFECT_IDS.has(voiceEffect.toLowerCase())) {
    return voiceEffect.toLowerCase()
  }
  return 'none'
}

function formatTextWithTags(text: string, voice: string, effect: string): string {
  const isEdge = voice === 'Male' || voice === 'Female'
  const voiceTag = isEdge ? (voice === 'Female' ? '[F]' : '[M]') : `[${voice}]`
  const effectTag = effect && effect !== 'none' ? `[${effect}]` : ''

  // Strip all leading bracket tags (voice + effect) or any known [effect] tags
  let body = (text || '').trimStart()
  // Remove leading [voice][effect] or [voice] tags
  body = body.replace(/^(?:\[[^\[\]]+\]\s*)+/, (match) => {
    // Only strip leading tags that are voice/gender/effect tags, preserve anything else
    const tags = match.match(/\[[^\[\]]+\]/g) || []
    const remaining: string[] = []
    for (let i = 0; i < tags.length; i++) {
      const inner = tags[i].slice(1, -1).trim().toLowerCase()
      const isEffect = VALID_VOICE_EFFECT_IDS.has(inner)
      const isFirstVoice = i === 0 && !isEffect
      if (!isFirstVoice && !isEffect) {
        remaining.push(tags[i])
      }
    }
    return remaining.length > 0 ? remaining.join('') + ' ' : ''
  })

  // Also strip any stray [effect] tag elsewhere in text
  for (const eid of VALID_VOICE_EFFECT_IDS) {
    if (eid === 'none') continue
    body = body.replace(new RegExp(`\\[\\s*${eid}\\s*\\]\\s*`, 'gi'), '')
  }

  body = body.trimStart()
  const prefix = `${voiceTag}${effectTag}`
  return body ? `${prefix} ${body}` : prefix
}

const localStart = ref(props.entry.start)
const localEnd = ref(props.entry.end)
const localText = ref(props.entry.text)
const localVoice = ref(resolveCurrentVoice(props.entry.text, props.entry.voice_profile))
const localEffect = ref(resolveCurrentEffect(props.entry.text, props.entry.voice_effect))

const startInputRef = ref<HTMLInputElement | null>(null)
const endInputRef = ref<HTMLInputElement | null>(null)
const voiceSelectRef = ref<HTMLSelectElement | null>(null)
const effectSelectRef = ref<HTMLSelectElement | null>(null)
const textInputRef = ref<HTMLTextAreaElement | null>(null)
const lastCursorPos = ref<number | null>(null)

function updateCursorPos() {
  if (textInputRef.value) {
    lastCursorPos.value = textInputRef.value.selectionStart
  }
}

const canSplit = computed(() => {
  const plain = (localText.value || '').replace(/\[[^\[\]]+\]/g, '').replace(/\\/g, '').trim()
  return plain.length > 0
})

function findSmartSplitIndex(text: string): number {
  // 1. Explicit backslash delimiter '\'
  const slashIdx = text.indexOf('\\')
  if (slashIdx !== -1) {
    return slashIdx
  }

  // 2. Active/last text cursor position (if strictly inside the text)
  const cursor = textInputRef.value && document.activeElement === textInputRef.value
    ? textInputRef.value.selectionStart
    : lastCursorPos.value
  if (cursor !== null && cursor > 0 && cursor < text.length) {
    return cursor
  }

  // 3. Newline fallback
  const newlineIdx = text.indexOf('\n')
  if (newlineIdx > 0 && newlineIdx < text.length - 1) {
    return newlineIdx
  }

  // 4. Dialogue dash fallback (after leading tags)
  const dashMatch = text.match(/\s+[-—]\s+/)
  if (dashMatch && dashMatch.index !== undefined && dashMatch.index > 0) {
    return dashMatch.index
  }

  // 5. Nearest space around midpoint of body text
  const leadingTagsMatch = text.match(/^(?:\[[^\[\]]+\]\s*)+/)
  const bodyStart = leadingTagsMatch ? leadingTagsMatch[0].length : 0
  const mid = bodyStart + Math.floor((text.length - bodyStart) / 2)
  const spaceAfter = text.indexOf(' ', mid)
  const spaceBefore = text.lastIndexOf(' ', mid)
  if (spaceAfter !== -1 && (spaceBefore <= bodyStart || spaceAfter - mid <= mid - spaceBefore)) {
    return spaceAfter
  }
  if (spaceBefore > bodyStart) {
    return spaceBefore
  }
  return mid
}

function onSplitClick() {
  if (!canSplit.value) return
  const raw = localText.value || ''
  const splitIdx = findSmartSplitIndex(raw)
  const isSlash = raw[splitIdx] === '\\'

  const rawPart1 = raw.slice(0, splitIdx).replace(/\\+$/, '').trim()
  const rawPart2 = raw.slice(isSlash ? splitIdx + 1 : splitIdx).replace(/^\\+/, '').trim()

  // Resolve voice & effect for part 1
  const chars = props.characterVoices || []
  const part1Voice = resolveCurrentVoice(rawPart1, localVoice.value)
  const part1Effect = detectEffectFromText(rawPart1) ?? localEffect.value ?? 'none'
  const part1Text = formatTextWithTags(rawPart1, part1Voice, part1Effect)

  // Resolve voice & effect for part 2 (check explicit tags first; otherwise keep part 1's voice)
  const explicitChar2 = detectCharacterFromText(rawPart2, chars)
  const explicitGender2 = detectGenderFromText(rawPart2)
  const part2Voice = explicitChar2 || explicitGender2 || part1Voice
  const part2Effect = detectEffectFromText(rawPart2) ?? localEffect.value ?? 'none'
  const part2Text = formatTextWithTags(rawPart2, part2Voice, part2Effect)

  localText.value = part1Text
  localVoice.value = part1Voice
  localEffect.value = part1Effect
  lastCursorPos.value = null

  emit('split-entry', {
    index: props.index,
    part1Text,
    part1Voice,
    part1Effect,
    part2Text,
    part2Voice,
    part2Effect
  })
}

function focusVoiceSelect() {
  voiceSelectRef.value?.focus()
}

defineExpose({ focusVoiceSelect })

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
  if (active !== effectSelectRef.value) {
    localEffect.value = resolveCurrentEffect(newVal.text, newVal.voice_effect)
  }
}, { deep: true })

watch(() => props.characterVoices, () => {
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
  const selected = localVoice.value
  if (!selected) return

  const updatedText = formatTextWithTags(localText.value, selected, localEffect.value)
  localText.value = updatedText

  emit('update-entry', {
    ...props.entry,
    voice_profile: selected,
    voice_effect: localEffect.value,
    text: updatedText
  }, true)
}

function onVoiceBlur() {
  onVoiceChange()
}

function onEffectChange() {
  const selectedEffect = localEffect.value || 'none'
  const updatedText = formatTextWithTags(localText.value, localVoice.value, selectedEffect)
  localText.value = updatedText

  emit('update-entry', {
    ...props.entry,
    voice_profile: localVoice.value,
    voice_effect: selectedEffect,
    text: updatedText
  }, true)
}

function onEffectBlur() {
  onEffectChange()
}

function onTextBlur() {
  const resolvedVoice = resolveCurrentVoice(localText.value, props.entry.voice_profile)
  if (resolvedVoice !== localVoice.value) {
    localVoice.value = resolvedVoice
  }
  const resolvedEffect = detectEffectFromText(localText.value) ?? 'none'
  if (resolvedEffect !== localEffect.value) {
    localEffect.value = resolvedEffect
  }
  emit('update-entry', {
    ...props.entry,
    text: localText.value,
    voice_profile: localVoice.value,
    voice_effect: localEffect.value
  }, true)
}

function onTextChange() {
  onTextBlur()
}

let activePreviewAudio: HTMLAudioElement | null = null

function previewAudio() {
  if (activePreviewAudio) {
    activePreviewAudio.pause()
    activePreviewAudio = null
  }
  const audioUrl = api.getEntryPreviewAudioUrl(
    props.projectId,
    props.chunkIndex,
    props.entry.id,
    localEffect.value || 'none',
    Date.now()
  )
  const audio = new Audio(audioUrl)
  activePreviewAudio = audio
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

  &.is-just-split {
    animation: splitRowFlash 1.5s ease-out;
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

.col-effect {
  width: 165px;

  .effect-select {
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
  width: 145px;
  white-space: nowrap;
  text-align: right;

  .split-btn:hover:not(:disabled) {
    color: var(--primary);
  }

  .merge-btn:hover:not(:disabled) {
    color: var(--accent);
  }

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

@keyframes splitRowFlash {
  0% {
    background: rgba(59, 130, 246, 0.28);
  }
  100% {
    background: transparent;
  }
}
</style>
