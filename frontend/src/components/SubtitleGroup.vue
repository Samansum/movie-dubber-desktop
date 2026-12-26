<template>
  <div
    class="subtitle-group"
    :class="{
      'is-expanded': isExpanded,
      'is-current-group': isChunkCurrent,
      'is-dropdown-open': isTranscribeMenuOpen
    }"
    :data-chunk-index="chunk.chunk_index"
  >
    <!-- Group Header -->
    <div
      class="group-header"
      :class="{ 'is-current-header': isChunkCurrent }"
      @click="toggleExpanded"
    >
      <div class="header-left">
        <ChevronRight :size="18" class="chevron" :class="{ rotated: isExpanded }" />
        <div class="title-block">
          <span class="group-title">SRT {{ chunk.subtitle_num }}</span>
          <span class="time-range">{{ formatTime(chunk.start_time) }} - {{ formatTime(chunk.end_time) }}</span>
          <span class="entries-badge">{{ entries.length }} entries</span>
          <span v-if="chunk.has_dubbed_audio" class="dubbed-badge">Dubbed</span>
          <!-- Active Time Indicator on SRT Group -->
          <span
            v-if="isChunkCurrent"
            class="current-indicator-badge"
            :class="{ 'is-playing': isPlaying }"
          >
            <span class="pulse-dot"></span>
            <span>{{ isPlaying ? 'Playing' : 'Active' }}</span>
          </span>
        </div>
      </div>

      <!-- Action buttons in Header -->
      <div class="header-actions" @click.stop>
        <!-- Play Button: plays video at start time of this chunk in video -->
        <button
          class="btn btn-secondary group-action-btn play-chunk-btn"
          title="Play video from the start time of this chunk"
          @click="playChunk"
        >
          <Play :size="14" />
          <span>Play</span>
        </button>

        <!-- Generate Chunk Audio Button -->
        <button
          class="btn btn-secondary group-action-btn gen-audio-btn"
          :disabled="chunk.isGeneratingAudio || entries.length === 0"
          title="Generate SRT audio"
          @click="onGenerateAudio"
        >
          <Wand2 v-if="!chunk.isGeneratingAudio" :size="14" />
          <Loader2 v-else :size="14" class="spin" />
          <span>{{ chunk.isGeneratingAudio ? 'Generating...' : 'Audio' }}</span>
        </button>

        <!-- Clear SRT Group Cache Button -->
        <button
          class="btn btn-secondary group-action-btn clear-cache-btn"
          :disabled="chunk.isGeneratingAudio || isClearingGroupCache"
          title="Clear cached audio for this SRT group"
          @click="onClearGroupCache"
        >
          <Trash2 v-if="!isClearingGroupCache" :size="14" />
          <Loader2 v-else :size="14" class="spin" />
          <span>{{ isClearingGroupCache ? 'Clearing...' : 'Audio' }}</span>
        </button>

        <!-- Transcribe Dropdown Action -->
        <div ref="transcribeDropdownRef" class="transcribe-dropdown">
          <button
            class="btn btn-secondary group-action-btn regen-sub-btn"
            :disabled="chunk.isRegeneratingSub"
            :title="chunk.has_no_background_audio ? 'Transcribe with Gemini (using clean audio without background sound), paste SRT, or select SRT file' : 'Transcribe with Gemini, paste SRT, or select SRT file'"
            @click="toggleTranscribeMenu"
          >
            <Sparkles v-if="!chunk.isRegeneratingSub" :size="14" />
            <Loader2 v-else :size="14" class="spin" />
            <span>{{ chunk.isRegeneratingSub ? 'Transcribing...' : 'Transcribe' }}</span>
            <ChevronDown :size="12" class="dropdown-caret" :class="{ open: isTranscribeMenuOpen }" />
          </button>

          <div v-if="isTranscribeMenuOpen" class="transcribe-menu" role="menu">
            <button
              class="transcribe-menu-item"
              role="menuitem"
              @click="handleTranscribeViaApi"
            >
              <Sparkles :size="14" />
              <span>Transcribe via API</span>
            </button>
            <button
              class="transcribe-menu-item"
              role="menuitem"
              @click="handlePasteSrt"
            >
              <ClipboardPaste :size="14" />
              <span>Paste SRT</span>
            </button>
            <button
              class="transcribe-menu-item"
              role="menuitem"
              @click="handleSelectSrt"
            >
              <FileUp :size="14" />
              <span>Select SRT</span>
            </button>
          </div>

          <input
            ref="srtFileInputRef"
            type="file"
            accept=".srt"
            class="hidden-file-input"
            @change="onSrtFileSelected"
          />
        </div>
      </div>
    </div>

    <!-- Group Content (SRT Entries Table) -->
    <div v-show="isExpanded" class="group-content">
      <div v-if="entries.length === 0" class="empty-entries">
        <p>No subtitles found for this chunk.</p>
        <button class="btn btn-primary" :disabled="chunk.isRegeneratingSub" @click="onRegenerateSub">
          <Sparkles v-if="!chunk.isRegeneratingSub" :size="14" />
          <Loader2 v-else :size="14" class="spin" />
          <span>{{ chunk.isRegeneratingSub ? 'Transcribing...' : 'Transcribe with Gemini' }}</span>
        </button>
      </div>

      <div v-else class="table-wrapper">
        <table class="srt-table">
          <thead>
            <tr>
              <th class="col-num">#</th>
              <th v-if="showSrtTimeColumns" class="col-time">Start</th>
              <th v-if="showSrtTimeColumns" class="col-time">End</th>
              <th class="col-text">Subtitle Text</th>
              <th class="col-voice">Voice</th>
              <th class="col-effect">Effect</th>
              <th class="col-actions">Actions</th>
            </tr>
          </thead>
          <tbody>
            <SrtEntryRow
              v-for="(entry, idx) in entries"
              :key="entry.id || idx"
              :ref="el => setEntryRowRef(idx, el)"
              :entry="entry"
              :index="idx"
              :chunk-index="chunk.chunk_index"
              :project-id="projectId"
              :is-active="activeEntryId === entry.id"
              :is-just-split="justSplitIndex === idx"
              :character-voices="voxcpmCharacters"
              :show-time-columns="showSrtTimeColumns"
              @update-entry="(updated, immediate) => onUpdateEntry(idx, updated, immediate)"
              @split-entry="onSplitEntry"
              @merge-with-prev="onMergeWithPrev"
              @regenerate-audio="onRegenerateEntryAudio"
              @delete-entry="onDeleteEntry"
              @seek-video="onSeekVideo"
            />
          </tbody>
        </table>

        <!-- Table Footer / Add Row -->
        <div class="table-footer">
          <button class="btn btn-outline btn-sm" @click="addNewEntry">
            <Plus :size="14" />
            Add Entry
          </button>
          <span v-if="saveStatus === 'saving'" class="saving-indicator">
            <Loader2 :size="12" class="spin" />
            Saving to SRT...
          </span>
          <span v-else-if="saveStatus === 'saved'" class="saved-indicator">
            <Check :size="12" />
            SRT file saved
          </span>
          <span v-else-if="hasUnsavedChanges" class="unsaved-indicator">Auto-saving...</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import {
  ChevronRight,
  ChevronDown,
  Play,
  Wand2,
  Sparkles,
  Loader2,
  Plus,
  Check,
  Trash2,
  ClipboardPaste,
  FileUp
} from 'lucide-vue-next'
import type { ChunkMeta, SrtEntry } from '../types'
import SrtEntryRow, { type SplitEntryPayload } from './SrtEntryRow.vue'
import { useProject } from '../composables/useProject'
import { useVideoPlayer } from '../composables/useVideoPlayer'
import { useSettings } from '../composables/useSettings'

const props = defineProps<{
  chunk: ChunkMeta
  projectId: string
  initiallyExpanded?: boolean
  expanded?: boolean
}>()

const emit = defineEmits(['play-chunk-at-time', 'toggle-expand', 'update:expanded'])

const {
  voxcpmCharacters,
  loadVoxCpmCharacters,
  saveChunkEntries,
  importChunkSrt,
  regenerateSubtitle,
  generateChunkAudio,
  regenerateEntryAudio,
  clearChunkCache
} = useProject()
const { currentTime, isPlaying, formatTime, seekTo, togglePlay, play, videoRef } = useVideoPlayer()
const { showSrtTimeColumns } = useSettings()

const isClearingGroupCache = ref(false)
const isTranscribeMenuOpen = ref(false)
const transcribeDropdownRef = ref<HTMLElement | null>(null)
const srtFileInputRef = ref<HTMLInputElement | null>(null)

function handleDocumentClick(e: MouseEvent) {
  if (!isTranscribeMenuOpen.value) return
  const target = e.target as Node | null
  if (transcribeDropdownRef.value && target && !transcribeDropdownRef.value.contains(target)) {
    isTranscribeMenuOpen.value = false
  }
}

onMounted(() => {
  loadVoxCpmCharacters()
  document.addEventListener('click', handleDocumentClick)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', handleDocumentClick)
})

const localExpanded = ref(props.initiallyExpanded === true)

const isExpanded = computed(() => {
  if (props.expanded !== undefined) {
    return props.expanded
  }
  return localExpanded.value
})

watch(() => props.initiallyExpanded, (val) => {
  if (val !== undefined) {
    localExpanded.value = val
  }
})

function toggleExpanded() {
  if (props.expanded !== undefined) {
    emit('toggle-expand')
    emit('update:expanded', !props.expanded)
  } else {
    localExpanded.value = !localExpanded.value
  }
}

const entries = ref<SrtEntry[]>([...(props.chunk.entries || [])])
const hasUnsavedChanges = ref(false)
const justSplitIndex = ref<number | null>(null)
let justSplitTimer: any = null
const entryRowRefs = ref<Record<number, InstanceType<typeof SrtEntryRow> | null>>({})

function setEntryRowRef(idx: number, el: any) {
  if (el) {
    entryRowRefs.value[idx] = el
  } else {
    delete entryRowRefs.value[idx]
  }
}

watch(() => props.chunk.entries, (newEntries) => {
  if (newEntries) {
    entries.value = [...newEntries]
  }
}, { deep: true })

const isChunkCurrent = computed(() => {
  return currentTime.value >= props.chunk.start_time && (currentTime.value < props.chunk.end_time || currentTime.value <= props.chunk.end_time + 0.05)
})

const activeEntryId = computed<number | null>(() => {
  if (!isChunkCurrent.value) return null
  const relTimeMs = (currentTime.value - props.chunk.start_time) * 1000
  const active = entries.value.find(e => relTimeMs >= e.start_ms && relTimeMs <= e.end_ms)
  return active ? active.id : null
})

function isEntryActive(entry: SrtEntry): boolean {
  return activeEntryId.value === entry.id
}

function playChunk() {
  // Plays video at start time of this chunk in video
  seekTo(props.chunk.start_time)
  if (videoRef.value && videoRef.value.paused) {
    play()
  }
  emit('play-chunk-at-time', props.chunk.chunk_index)
}

const saveStatus = ref<'idle' | 'saving' | 'saved'>('idle')
const isSaving = ref(false)
const savePending = ref(false)
let saveTimeout: any = null
let savedTimer: any = null

function triggerSave(immediate = false) {
  hasUnsavedChanges.value = true

  if (immediate) {
    if (saveTimeout) {
      clearTimeout(saveTimeout)
      saveTimeout = null
    }
    executeSave()
  } else {
    if (saveTimeout) clearTimeout(saveTimeout)
    saveTimeout = setTimeout(() => {
      executeSave()
    }, 1000)
  }
}

async function executeSave() {
  if (saveTimeout) {
    clearTimeout(saveTimeout)
    saveTimeout = null
  }

  if (isSaving.value) {
    savePending.value = true
    return
  }

  isSaving.value = true
  saveStatus.value = 'saving'

  try {
    const saved = await saveChunkEntries(props.chunk.chunk_index, entries.value)
    if (saved) {
      entries.value = [...saved]
    }
    saveStatus.value = 'saved'
    hasUnsavedChanges.value = false
    if (savedTimer) clearTimeout(savedTimer)
    savedTimer = setTimeout(() => {
      if (saveStatus.value === 'saved') {
        saveStatus.value = 'idle'
      }
    }, 2500)
  } catch (err) {
    console.error('Failed to save SRT updates:', err)
  } finally {
    isSaving.value = false
    if (savePending.value) {
      savePending.value = false
      executeSave()
    }
  }
}

async function onRegenerateSub() {
  await regenerateSubtitle(props.chunk.chunk_index)
  entries.value = [...(props.chunk.entries || [])]
}

function toggleTranscribeMenu() {
  if (props.chunk.isRegeneratingSub) return
  isTranscribeMenuOpen.value = !isTranscribeMenuOpen.value
}

async function handleTranscribeViaApi() {
  isTranscribeMenuOpen.value = false
  await onRegenerateSub()
}

function markSrtSaved() {
  hasUnsavedChanges.value = false
  saveStatus.value = 'saved'
  if (savedTimer) clearTimeout(savedTimer)
  savedTimer = setTimeout(() => {
    if (saveStatus.value === 'saved') {
      saveStatus.value = 'idle'
    }
  }, 2500)
}

async function handlePasteSrt() {
  isTranscribeMenuOpen.value = false
  try {
    if (!navigator.clipboard?.readText) {
      alert('Clipboard access is not available in this environment.')
      return
    }
    const clipboardText = await navigator.clipboard.readText()
    if (!clipboardText || !clipboardText.trim()) {
      alert('Clipboard is empty.')
      return
    }
    await importChunkSrt(props.chunk.chunk_index, clipboardText)
    entries.value = [...(props.chunk.entries || [])]
    markSrtSaved()
  } catch (err: any) {
    console.error('Failed to paste SRT:', err)
    alert(err?.message || 'Failed to paste SRT from clipboard.')
  }
}

function handleSelectSrt() {
  isTranscribeMenuOpen.value = false
  srtFileInputRef.value?.click()
}

async function onSrtFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return

  try {
    const content = await file.text()
    await importChunkSrt(props.chunk.chunk_index, content)
    entries.value = [...(props.chunk.entries || [])]
    markSrtSaved()
  } catch (err: any) {
    console.error('Failed to import SRT file:', err)
    alert(err?.message || 'Failed to import selected SRT file.')
  }
}

async function onGenerateAudio() {
  if (hasUnsavedChanges.value || isSaving.value || savePending.value) {
    await executeSave()
  }
  await generateChunkAudio(props.chunk.chunk_index)
}

async function onClearGroupCache() {
  if (isClearingGroupCache.value) return
  if (!confirm(`Clear cached audio for SRT ${props.chunk.subtitle_num}? This will remove generated TTS audio for this SRT group.`)) {
    return
  }
  isClearingGroupCache.value = true
  try {
    await clearChunkCache(props.chunk.chunk_index)
  } finally {
    isClearingGroupCache.value = false
  }
}

async function onRegenerateEntryAudio(entry: SrtEntry) {
  if (hasUnsavedChanges.value || isSaving.value || savePending.value) {
    await executeSave()
  }
  await regenerateEntryAudio(props.chunk.chunk_index, entry)
}

function onUpdateEntry(idx: number, updated: SrtEntry, immediate = true) {
  const current = entries.value[idx]
  const prev = entries.value[idx - 1]
  const next = entries.value[idx + 1]

  let s_ms = updated.start_ms !== undefined ? updated.start_ms : 0
  let e_ms = updated.end_ms !== undefined ? updated.end_ms : (s_ms + 1500)

  // 1. If start time of a entry is smaller than endtime of previous entry update the start time to end time of previous entry.
  if (prev && prev.end_ms !== undefined && s_ms < prev.end_ms) {
    s_ms = prev.end_ms
  }

  // 2. If start time of entry is bigger than start time of next entry set the start time to same as end time of its previous entry.
  if (next && next.start_ms !== undefined && s_ms > next.start_ms) {
    s_ms = (prev && prev.end_ms !== undefined) ? prev.end_ms : 0
  }

  // 3. If end time of a entry is smaller than its start time use next entry start time as end time.
  if (e_ms < s_ms) {
    e_ms = (next && next.start_ms !== undefined) ? next.start_ms : (s_ms + 1000)
  }

  // 4. If end time of entry is bigger than start time of next entry cap it to start time of next entry.
  if (next && next.start_ms !== undefined && e_ms > next.start_ms) {
    e_ms = next.start_ms
  }

  const newEntry: SrtEntry = {
    ...updated,
    start_ms: s_ms,
    end_ms: e_ms,
    start: msToSrt(s_ms),
    end: msToSrt(e_ms)
  }

  const isChanged = !current ||
    current.start_ms !== newEntry.start_ms ||
    current.end_ms !== newEntry.end_ms ||
    current.start !== newEntry.start ||
    current.end !== newEntry.end ||
    current.voice_profile !== newEntry.voice_profile ||
    (current.voice_effect || 'none') !== (newEntry.voice_effect || 'none') ||
    current.text !== newEntry.text

  entries.value[idx] = newEntry

  if (isChanged || hasUnsavedChanges.value) {
    triggerSave(immediate)
  }
}

function onDeleteEntry(idx: number) {
  entries.value.splice(idx, 1)
  entries.value.forEach((e, i) => { e.id = i + 1 })
  triggerSave(true)
}

function stripBracketTags(text: string): string {
  return (text || '').replace(/\[[^\[\]]+\]/g, '').trim()
}

function onSplitEntry(payload: SplitEntryPayload) {
  const { index, part1Text, part1Voice, part1Effect, part2Text, part2Voice, part2Effect } = payload
  const original = entries.value[index]
  if (!original) return

  const startMs = original.start_ms ?? 0
  const endMs = Math.max(startMs + 2, original.end_ms ?? (startMs + 2000))
  const duration = endMs - startMs

  let splitMs: number | null = null

  // 1. Playhead-aware split if video playhead is currently inside this entry
  if (isChunkCurrent.value) {
    const relTimeMs = Math.round((currentTime.value - props.chunk.start_time) * 1000)
    const margin = Math.min(150, Math.floor(duration / 4))
    if (relTimeMs >= startMs + margin && relTimeMs <= endMs - margin) {
      splitMs = relTimeMs
    }
  }

  // 2. Proportional split by plain text length
  if (splitMs === null) {
    const len1 = Math.max(1, stripBracketTags(part1Text).length)
    const len2 = Math.max(1, stripBracketTags(part2Text).length)
    const ratio = len1 / (len1 + len2)
    const minSlice = Math.min(300, Math.floor(duration / 2))
    const rawSplit = startMs + Math.round(duration * ratio)
    splitMs = Math.max(startMs + minSlice, Math.min(endMs - minSlice, rawSplit))
  }

  const firstEntry: SrtEntry = {
    ...original,
    start_ms: startMs,
    end_ms: splitMs,
    start: msToSrt(startMs),
    end: msToSrt(splitMs),
    text: part1Text,
    voice_profile: part1Voice,
    voice_effect: part1Effect
  }

  const secondEntry: SrtEntry = {
    id: original.id + 1,
    start_ms: splitMs,
    end_ms: endMs,
    start: msToSrt(splitMs),
    end: msToSrt(endMs),
    text: part2Text,
    voice_profile: part2Voice,
    voice_effect: part2Effect
  }

  entries.value.splice(index, 1, firstEntry, secondEntry)
  entries.value.forEach((e, i) => { e.id = i + 1 })

  justSplitIndex.value = index + 1
  if (justSplitTimer) clearTimeout(justSplitTimer)
  justSplitTimer = setTimeout(() => {
    justSplitIndex.value = null
  }, 1600)

  triggerSave(true)

  nextTick(() => {
    entryRowRefs.value[index + 1]?.focusVoiceSelect()
  })
}

function onMergeWithPrev(idx: number) {
  if (idx <= 0 || idx >= entries.value.length) return
  const prev = entries.value[idx - 1]
  const curr = entries.value[idx]
  if (!prev || !curr) return

  const prevBody = stripBracketTags(prev.text)
  const currBody = stripBracketTags(curr.text)
  const mergedBody = [prevBody, currBody].filter(Boolean).join(' ')

  // Preserve leading tags from the previous entry
  const leadingTagsMatch = (prev.text || '').match(/^(?:\[[^\[\]]+\]\s*)+/)
  const prefix = leadingTagsMatch ? leadingTagsMatch[0].trim() : ''
  const mergedText = prefix ? (mergedBody ? `${prefix} ${mergedBody}` : prefix) : mergedBody

  const startMs = Math.min(prev.start_ms ?? 0, curr.start_ms ?? 0)
  const endMs = Math.max(prev.end_ms ?? startMs, curr.end_ms ?? startMs)

  const mergedEntry: SrtEntry = {
    ...prev,
    start_ms: startMs,
    end_ms: endMs,
    start: msToSrt(startMs),
    end: msToSrt(endMs),
    text: mergedText
  }

  entries.value.splice(idx - 1, 2, mergedEntry)
  entries.value.forEach((e, i) => { e.id = i + 1 })
  triggerSave(true)
}

function addNewEntry() {
  const lastEntry = entries.value[entries.value.length - 1]
  const lastEndMs = lastEntry ? lastEntry.end_ms : 0
  const newStartMs = lastEndMs + 500
  const newEndMs = newStartMs + 3000

  const newEntry: SrtEntry = {
    id: entries.value.length + 1,
    start: msToSrt(newStartMs),
    end: msToSrt(newEndMs),
    start_ms: newStartMs,
    end_ms: newEndMs,
    text: '',
    voice_profile: 'Male',
    voice_effect: 'none'
  }
  entries.value.push(newEntry)
  triggerSave(true)
}

function onSeekVideo(startStr: string) {
  const [h, m, rest] = startStr.split(':')
  const [s, ms] = (rest || '').split(',')
  const sec = parseInt(h || '0') * 3600 + parseInt(m || '0') * 60 + parseInt(s || '0') + parseInt(ms || '0') / 1000
  seekTo(props.chunk.start_time + sec)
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
</script>

<style scoped lang="scss">
.subtitle-group {
  position: relative;
  border: 1px solid var(--border-color);
  background: var(--bg-surface);
  border-radius: var(--radius-md);
  margin-bottom: 12px;
  overflow: hidden;
  transition: border-color 0.2s ease, box-shadow 0.2s ease;

  &.is-dropdown-open {
    overflow: visible;
    z-index: 25;

    .group-header {
      border-radius: var(--radius-md);
    }

    &.is-expanded .group-header {
      border-bottom-left-radius: 0;
      border-bottom-right-radius: 0;
    }

    .group-content {
      border-bottom-left-radius: var(--radius-md);
      border-bottom-right-radius: var(--radius-md);
    }
  }

  &.is-expanded {
    border-color: #3f424a;
  }

  &.is-current-group {
    border-color: var(--primary);
    box-shadow: 0 0 0 1px rgba(59, 130, 246, 0.4), 0 4px 16px var(--primary-glow);

    .group-header {
      background: rgba(59, 130, 246, 0.1);

      &:hover {
        background: rgba(59, 130, 246, 0.16);
      }
    }

    .group-title {
      color: var(--accent);
      font-weight: 700;
    }
  }
}

.group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: rgba(28, 29, 33, 0.5);
  cursor: pointer;
  user-select: none;
  gap: 12px;
  transition: background 0.15s ease;

  &:hover {
    background: rgba(37, 39, 44, 0.7);
  }

  &.is-current-header {
    border-left: 3px solid var(--primary);
    padding-left: 11px;
  }
}

.current-indicator-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 10px;
  background: rgba(59, 130, 246, 0.2);
  color: #93c5fd;
  border: 1px solid rgba(59, 130, 246, 0.4);

  .pulse-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #38bdf8;
    box-shadow: 0 0 6px #38bdf8;
  }

  &.is-playing {
    background: rgba(56, 189, 248, 0.2);
    color: #bae6fd;
    border-color: rgba(56, 189, 248, 0.5);

    .pulse-dot {
      background: #38bdf8;
      animation: pulse-glow 1.4s ease-in-out infinite;
    }
  }
}

@keyframes pulse-glow {
  0% {
    transform: scale(0.9);
    opacity: 0.7;
    box-shadow: 0 0 2px #38bdf8;
  }
  50% {
    transform: scale(1.2);
    opacity: 1;
    box-shadow: 0 0 8px #38bdf8;
  }
  100% {
    transform: scale(0.9);
    opacity: 0.7;
    box-shadow: 0 0 2px #38bdf8;
  }
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;

  .chevron {
    color: var(--text-dim);
    transition: transform 0.2s ease;

    &.rotated {
      transform: rotate(90deg);
    }
  }

  .title-block {
    display: flex;
    align-items: center;
    gap: 10px;

    .group-title {
      font-weight: 600;
      font-size: 14px;
      color: var(--text-main);
      text-wrap: nowrap;
    }

    .time-range {
      font-family: var(--font-mono);
      font-size: 11px;
      color: var(--text-muted);
      background: rgba(20, 21, 24, 0.7);
      padding: 2px 8px;
      border-radius: 4px;
      border: 1px solid var(--border-color);
    }

    .entries-badge {
      font-size: 11px;
      color: var(--text-dim);
    }

    .dubbed-badge {
      font-size: 10px;
      font-weight: 600;
      padding: 2px 7px;
      border-radius: 10px;
      background: rgba(16, 185, 129, 0.15);
      color: #6ee7b7;
      border: 1px solid rgba(16, 185, 129, 0.3);
    }
  }
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;

  .group-action-btn {
    padding: 5px 10px;
    font-size: 12px;
  }

  .play-chunk-btn {
    border-color: rgba(56, 189, 248, 0.3);
    color: #7dd3fc;

    &:hover:not(:disabled) {
      background: rgba(56, 189, 248, 0.15);
      border-color: var(--accent);
    }
  }

  .gen-audio-btn {
    border-color: rgba(59, 130, 246, 0.35);
    color: #93c5fd;

    &:hover:not(:disabled) {
      background: rgba(59, 130, 246, 0.15);
      border-color: var(--primary);
    }
  }

  .regen-sub-btn {
    border-color: rgba(245, 158, 11, 0.3);
    color: #fde68a;

    &:hover:not(:disabled) {
      background: rgba(245, 158, 11, 0.15);
      border-color: var(--warning);
    }
  }

  .transcribe-dropdown {
    position: relative;
  }

  .dropdown-caret {
    transition: transform 0.15s ease;

    &.open {
      transform: rotate(180deg);
    }
  }

  .transcribe-menu {
    position: absolute;
    top: calc(100% + 6px);
    right: 0;
    min-width: 180px;
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    box-shadow: 0 10px 25px rgba(0, 0, 0, 0.45);
    padding: 4px;
    z-index: 30;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .transcribe-menu-item {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 7px 10px;
    border: none;
    border-radius: 4px;
    background: transparent;
    color: var(--text-main);
    font-size: 12px;
    font-weight: 500;
    text-align: left;
    cursor: pointer;
    transition: background 0.12s ease, color 0.12s ease;

    &:hover {
      background: var(--bg-card-hover);
      color: #fde68a;
    }
  }

  .hidden-file-input {
    display: none;
  }

  .clear-cache-btn {
    border-color: rgba(239, 68, 68, 0.3);
    color: #fca5a5;

    &:hover:not(:disabled) {
      background: rgba(239, 68, 68, 0.15);
      border-color: var(--danger);
    }
  }
}

.group-content {
  border-top: 1px solid var(--border-color);
  background: var(--bg-surface);
}

.empty-entries {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 30px 16px;
  color: var(--text-dim);
  font-size: 13px;
}

.table-wrapper {
  overflow-x: auto;
}

.srt-table {
  width: 100%;
  border-collapse: collapse;

  thead {
    background: rgba(20, 21, 24, 0.95);
    border-bottom: 1px solid var(--border-color);

    th {
      padding: 7px 10px;
      font-size: 11px;
      font-weight: 600;
      color: var(--text-dim);
      text-transform: uppercase;
      letter-spacing: 0.5px;
      text-align: left;
    }
  }
}

.table-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: rgba(20, 21, 24, 0.5);
  border-top: 1px solid var(--border-light);

  .btn-sm {
    padding: 4px 10px;
    font-size: 12px;
  }

  .saving-indicator {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    color: var(--primary);
  }

  .saved-indicator {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--success);
    font-weight: 500;
  }

  .unsaved-indicator {
    font-size: 11px;
    color: var(--accent);
    font-style: italic;
  }
}
</style>

