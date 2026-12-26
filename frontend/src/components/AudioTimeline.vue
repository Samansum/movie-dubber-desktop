<template>
  <div class="audio-timeline-panel" :class="{ 'is-collapsed': isCollapsed }">
    <!-- Timeline Header -->
    <div class="timeline-header">
      <div class="header-left" @click="isCollapsed = !isCollapsed">
        <ChevronDown :size="15" class="collapse-icon" :class="{ collapsed: isCollapsed }" />
        <AudioLines :size="15" class="timeline-icon" />
        <span class="timeline-title">Audio Timeline</span>
        <template v-if="chunk">
          <span class="srt-badge">SRT {{ chunk.subtitle_num }}</span>
          <span class="chunk-time">{{ formatClock(chunk.start_time) }} - {{ formatClock(chunk.end_time) }}</span>
          <span class="tracks-badge">{{ trackCount }} {{ trackCount === 1 ? 'track' : 'tracks' }}</span>
        </template>
      </div>

      <div class="header-controls" v-if="!isCollapsed && chunk">
        <span v-if="dragTooltip" class="drag-time-pill">{{ dragTooltip }}</span>
        <div class="zoom-controls">
          <button
            type="button"
            class="btn btn-icon zoom-btn"
            title="Zoom Out"
            @click="adjustZoom(-15)"
          >
            <ZoomOut :size="13" />
          </button>
          <input
            v-model.number="pxPerSec"
            type="range"
            min="20"
            max="220"
            step="5"
            class="zoom-slider"
            title="Timeline Zoom"
          />
          <button
            type="button"
            class="btn btn-icon zoom-btn"
            title="Zoom In"
            @click="adjustZoom(15)"
          >
            <ZoomIn :size="13" />
          </button>
        </div>
      </div>
    </div>

    <!-- Timeline Body -->
    <div v-if="!isCollapsed" class="timeline-body">
      <div v-if="!chunk" class="timeline-empty">
        <span>Load a project to view audio timeline</span>
      </div>

      <div v-else-if="entries.length === 0" class="timeline-empty">
        <span>No subtitle entries in SRT {{ chunk.subtitle_num }}</span>
      </div>

      <div
        v-else
        ref="scrollViewportRef"
        class="timeline-viewport"
        @wheel="onWheel"
      >
        <div class="timeline-canvas" :style="{ width: `${canvasWidthPx}px` }">
          <!-- Time Ruler (Click to seek) -->
          <div class="timeline-ruler" @click="onSeekClick">
            <div
              v-for="tick in rulerTicks"
              :key="tick.ms"
              class="ruler-tick"
              :class="{ 'is-major': tick.major }"
              :style="{ left: `${msToPx(tick.ms)}px` }"
            >
              <span v-if="tick.major" class="tick-label">{{ tick.label }}</span>
            </div>
          </div>

          <!-- Tracks Container (Click outside clips to seek) -->
          <div
            class="tracks-container"
            :style="{ height: `${Math.max(1, trackCount) * TRACK_HEIGHT + TRACK_PAD_Y * 2}px` }"
            @click="onTracksClick"
          >
            <!-- Track Lane Backgrounds -->
            <div
              v-for="tIdx in trackCount"
              :key="tIdx"
              class="track-lane"
              :style="{
                top: `${TRACK_PAD_Y + (tIdx - 1) * TRACK_HEIGHT}px`,
                height: `${TRACK_HEIGHT - 10}px`
              }"
            >
              <span class="track-label">T{{ tIdx }}</span>
            </div>

            <!-- Snap Guide Line -->
            <div
              v-if="snapGuideMs !== null"
              class="snap-guide"
              :style="{ left: `${msToPx(snapGuideMs)}px` }"
            />

            <!-- Audio Clips -->
            <div
              v-for="clip in laidOutClips"
              :key="clip.entry.id"
              class="audio-clip"
              :class="{
                'is-active': activeEntryId === clip.entry.id,
                'is-selected': selectedEntryId === clip.entry.id,
                'is-dragging': dragState?.entryId === clip.entry.id,
                'no-audio': !clip.hasAudio
              }"
              :style="{
                left: `${msToPx(clip.startMs)}px`,
                width: `${Math.max(16, msToPx(clip.durationMs))}px`,
                top: `${TRACK_PAD_Y + clip.trackIndex * TRACK_HEIGHT}px`,
                height: `${TRACK_HEIGHT - 10}px`
              }"
              :title="clipTooltip(clip)"
              @pointerdown.stop="onClipPointerDown($event, clip, 'move')"
            >
              <div
                class="clip-handle clip-handle-left"
                title="Drag to adjust start time"
                @pointerdown.stop="onClipPointerDown($event, clip, 'resize-start')"
              />
              <div class="clip-header">
                <span class="clip-id">#{{ clip.entry.id }}</span>
                <span class="clip-dur">{{ (clip.durationMs / 1000).toFixed(2) }}s</span>
              </div>
              <div class="clip-text">{{ clip.entry.text || '...' }}</div>
              <div
                class="clip-handle clip-handle-right"
                title="Drag to adjust end time"
                @pointerdown.stop="onClipPointerDown($event, clip, 'resize-end')"
              />
            </div>

            <!-- Playhead -->
            <div
              v-if="playheadMs !== null"
              class="playhead-line"
              :style="{ left: `${msToPx(playheadMs)}px` }"
            >
              <div class="playhead-head" />
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { ChevronDown, AudioLines, ZoomIn, ZoomOut } from 'lucide-vue-next'
import type { ChunkMeta, SrtEntry } from '../types'

interface LaidOutClip {
  entry: SrtEntry
  startMs: number
  durationMs: number
  endTimelineMs: number
  trackIndex: number
  hasAudio: boolean
}

type DragMode = 'move' | 'resize-start' | 'resize-end'

interface DragState {
  mode: DragMode
  entryId: number
  origStartMs: number
  origEndMs: number
  origTimelineEndMs: number
  durationMs: number
  startClientX: number
  currentStartMs: number
  currentEndMs: number
}

const props = defineProps<{
  chunk: ChunkMeta | null
  currentTime: number
  isPlaying: boolean
  activeEntryId: number | null
}>()

const emit = defineEmits<{
  (e: 'seek-video', timeSeconds: number): void
  (e: 'update-entry-timing', payload: {
    chunkIndex: number
    entryId: number
    startMs: number
    endMs: number
    resized?: boolean
  }): void
}>()

const TRACK_HEIGHT = 48
const TRACK_PAD_Y = 18
const SNAP_THRESHOLD_PX = 8
const MIN_CLIP_MS = 100

const isCollapsed = ref(false)
const pxPerSec = ref(65)
const scrollViewportRef = ref<HTMLElement | null>(null)
const selectedEntryId = ref<number | null>(null)
const dragState = ref<DragState | null>(null)
const snapGuideMs = ref<number | null>(null)

watch(() => props.chunk?.chunk_index, () => {
  selectedEntryId.value = null
})

const entries = computed<SrtEntry[]>(() => props.chunk?.entries || [])

const chunkDurationMs = computed<number>(() => {
  if (!props.chunk) return 10000
  const fromMeta = Math.round((props.chunk.duration || (props.chunk.end_time - props.chunk.start_time) || 10) * 1000)
  let maxEnd = fromMeta
  for (const e of entries.value) {
    const isDragged = dragState.value?.entryId === e.id
    const start = isDragged ? dragState.value!.currentStartMs : (e.start_ms ?? 0)
    const dur = isDragged
      ? Math.max(MIN_CLIP_MS, dragState.value!.currentEndMs - dragState.value!.currentStartMs)
      : getEntryAudioDurationMs(e)
    if (start + dur > maxEnd) maxEnd = start + dur
    if ((e.end_ms ?? 0) > maxEnd) maxEnd = e.end_ms
  }
  return Math.max(1000, maxEnd)
})

const canvasWidthPx = computed<number>(() => {
  return Math.max(400, Math.ceil((chunkDurationMs.value / 1000) * pxPerSec.value) + 40)
})

function getEntryAudioDurationMs(entry: SrtEntry): number {
  if (entry.audio_duration_ms && entry.audio_duration_ms > 0) {
    return entry.audio_duration_ms
  }
  const slot = (entry.end_ms ?? 0) - (entry.start_ms ?? 0)
  return Math.max(250, slot > 0 ? slot : 1000)
}

function msToPx(ms: number): number {
  return (ms / 1000) * pxPerSec.value
}

function pxToMs(px: number): number {
  return Math.round((px / pxPerSec.value) * 1000)
}

// Greedy interval packing: Track 1 -> Track 2 -> Track 3 ... on overlap
const laidOutClips = computed<LaidOutClip[]>(() => {
  const raw = entries.value.map((entry) => {
    const isDragged = dragState.value?.entryId === entry.id
    const startMs = isDragged ? dragState.value!.currentStartMs : Math.max(0, entry.start_ms ?? 0)
    const durationMs = isDragged
      ? Math.max(MIN_CLIP_MS, dragState.value!.currentEndMs - dragState.value!.currentStartMs)
      : getEntryAudioDurationMs(entry)
    return {
      entry,
      startMs,
      durationMs,
      endTimelineMs: startMs + durationMs,
      trackIndex: 0,
      hasAudio: Boolean(entry.has_audio)
    }
  })

  raw.sort((a, b) => {
    if (a.startMs !== b.startMs) return a.startMs - b.startMs
    return (a.entry.id ?? 0) - (b.entry.id ?? 0)
  })

  const trackLastEndMs: number[] = []
  for (const clip of raw) {
    let assigned = -1
    for (let t = 0; t < trackLastEndMs.length; t++) {
      // Allow 2ms tolerance so touching clips stay on the same track
      if (clip.startMs >= trackLastEndMs[t] - 2) {
        assigned = t
        break
      }
    }
    if (assigned === -1) {
      assigned = trackLastEndMs.length
      trackLastEndMs.push(clip.endTimelineMs)
    } else {
      trackLastEndMs[assigned] = Math.max(trackLastEndMs[assigned], clip.endTimelineMs)
    }
    clip.trackIndex = assigned
  }

  return raw
})

const trackCount = computed<number>(() => {
  if (laidOutClips.value.length === 0) return 1
  return Math.max(1, ...laidOutClips.value.map(c => c.trackIndex + 1))
})

const playheadMs = computed<number | null>(() => {
  if (!props.chunk) return null
  const relMs = Math.round((props.currentTime - props.chunk.start_time) * 1000)
  if (relMs < -50 || relMs > chunkDurationMs.value + 50) return null
  return Math.max(0, relMs)
})

// Auto-scroll timeline horizontally to follow playhead while playing
watch(playheadMs, (ms) => {
  if (ms === null || !props.isPlaying || dragState.value || !scrollViewportRef.value) return
  const vp = scrollViewportRef.value
  const x = msToPx(ms)
  const left = vp.scrollLeft
  const width = vp.clientWidth
  if (x < left + 20 || x > left + width - 40) {
    vp.scrollTo({ left: Math.max(0, x - width * 0.25), behavior: 'auto' })
  }
})

// Ruler ticks
const rulerTicks = computed(() => {
  const stepSec = pxPerSec.value >= 120 ? 1 : pxPerSec.value >= 55 ? 2 : pxPerSec.value >= 30 ? 5 : 10
  const minorDiv = stepSec === 1 ? 2 : stepSec === 2 ? 2 : 5
  const minorMs = (stepSec * 1000) / minorDiv
  const totalMs = chunkDurationMs.value
  const ticks: { ms: number; major: boolean; label: string }[] = []

  for (let ms = 0; ms <= totalMs; ms += minorMs) {
    const isMajor = Math.round(ms) % (stepSec * 1000) === 0
    ticks.push({
      ms,
      major: isMajor,
      label: isMajor ? formatShortMs(ms) : ''
    })
  }
  return ticks
})

const dragTooltip = computed<string>(() => {
  if (!dragState.value) return ''
  const ds = dragState.value
  const durSec = ((ds.currentEndMs - ds.currentStartMs) / 1000).toFixed(2)
  if (ds.mode === 'resize-start') {
    return `#${ds.entryId} Start: ${formatShortMs(ds.currentStartMs, true)} (${durSec}s)`
  }
  if (ds.mode === 'resize-end') {
    return `#${ds.entryId} End: ${formatShortMs(ds.currentEndMs, true)} (${durSec}s)`
  }
  return `#${ds.entryId} → ${formatShortMs(ds.currentStartMs, true)}`
})

function formatShortMs(ms: number, withMillis = false): string {
  const totalSec = Math.max(0, ms / 1000)
  const m = Math.floor(totalSec / 60)
  const s = Math.floor(totalSec % 60)
  const remMs = Math.round(ms % 1000)
  if (withMillis) {
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${String(remMs).padStart(3, '0')}`
  }
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function formatClock(seconds: number): string {
  if (isNaN(seconds) || seconds < 0) return '00:00'
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = Math.floor(seconds % 60)
  if (h > 0) {
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  }
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function clipTooltip(clip: LaidOutClip): string {
  const startStr = formatShortMs(clip.startMs, true)
  const durStr = (clip.durationMs / 1000).toFixed(2)
  const status = clip.hasAudio ? 'Generated audio' : 'No TTS yet (using SRT slot)'
  return `#${clip.entry.id} | Start: ${startStr} | Length: ${durStr}s (${status})\n${clip.entry.text}`
}

function adjustZoom(delta: number) {
  pxPerSec.value = Math.min(220, Math.max(20, pxPerSec.value + delta))
}

function onWheel(e: WheelEvent) {
  if (e.ctrlKey) {
    e.preventDefault()
    adjustZoom(e.deltaY < 0 ? 15 : -15)
  } else if (scrollViewportRef.value && Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
    scrollViewportRef.value.scrollLeft += e.deltaY
    e.preventDefault()
  }
}

function onSeekClick(e: MouseEvent) {
  if (!props.chunk || !scrollViewportRef.value) return
  const target = e.currentTarget as HTMLElement
  const rect = target.getBoundingClientRect()
  const clickX = Math.max(0, e.clientX - rect.left)
  const offsetSec = clickX / pxPerSec.value
  emit('seek-video', props.chunk.start_time + offsetSec)
}

function onTracksClick(e: MouseEvent) {
  const el = e.target as HTMLElement | null
  if (el?.closest('.audio-clip')) return
  selectedEntryId.value = null
  onSeekClick(e)
}

function getSnapTargets(excludeEntryId: number): number[] {
  const targets: number[] = [0]
  if (playheadMs.value !== null) targets.push(playheadMs.value)
  for (const other of laidOutClips.value) {
    if (other.entry.id === excludeEntryId) continue
    targets.push(other.startMs, other.endTimelineMs)
  }
  return targets
}

function onClipPointerDown(e: PointerEvent, clip: LaidOutClip, mode: DragMode = 'move') {
  if (e.button !== 0 || !props.chunk) return
  e.preventDefault()

  selectedEntryId.value = clip.entry.id

  const origStartMs = clip.entry.start_ms ?? clip.startMs
  const origEndMs = Math.max(origStartMs + MIN_CLIP_MS, clip.entry.end_ms ?? (origStartMs + clip.durationMs))
  const origTimelineEndMs = origStartMs + clip.durationMs

  dragState.value = {
    mode,
    entryId: clip.entry.id,
    origStartMs,
    origEndMs,
    origTimelineEndMs,
    durationMs: clip.durationMs,
    startClientX: e.clientX,
    currentStartMs: origStartMs,
    currentEndMs: origTimelineEndMs
  }
  snapGuideMs.value = null

  const onMove = (moveEvt: PointerEvent) => {
    if (!dragState.value || !props.chunk) return
    const ds = dragState.value
    const deltaPx = moveEvt.clientX - ds.startClientX
    const deltaMs = pxToMs(deltaPx)
    const snapThresholdMs = pxToMs(SNAP_THRESHOLD_PX)
    const targets = moveEvt.altKey ? [] : getSnapTargets(ds.entryId)
    let snappedAt: number | null = null

    if (ds.mode === 'move') {
      const maxStart = Math.max(0, chunkDurationMs.value - MIN_CLIP_MS)
      let candidate = Math.max(0, Math.min(maxStart, ds.origStartMs + deltaMs))

      if (targets.length > 0) {
        let bestDist = snapThresholdMs + 1
        for (const t of targets) {
          const dStart = Math.abs(candidate - t)
          if (dStart < bestDist) {
            bestDist = dStart
            candidate = Math.max(0, Math.min(maxStart, t))
            snappedAt = t
          }
          const dEnd = Math.abs((candidate + ds.durationMs) - t)
          if (dEnd < bestDist) {
            bestDist = dEnd
            candidate = Math.max(0, Math.min(maxStart, t - ds.durationMs))
            snappedAt = t
          }
        }
      }

      ds.currentStartMs = Math.round(candidate)
      ds.currentEndMs = Math.round(candidate + ds.durationMs)
    } else if (ds.mode === 'resize-start') {
      const maxStart = Math.max(0, ds.origTimelineEndMs - MIN_CLIP_MS)
      let candidate = Math.max(0, Math.min(maxStart, ds.origStartMs + deltaMs))

      if (targets.length > 0) {
        let bestDist = snapThresholdMs + 1
        for (const t of targets) {
          const d = Math.abs(candidate - t)
          if (d < bestDist && t <= maxStart && t >= 0) {
            bestDist = d
            candidate = t
            snappedAt = t
          }
        }
      }

      ds.currentStartMs = Math.round(candidate)
      ds.currentEndMs = ds.origTimelineEndMs
    } else if (ds.mode === 'resize-end') {
      const minEnd = ds.origStartMs + MIN_CLIP_MS
      const maxEnd = Math.max(minEnd, chunkDurationMs.value)
      let candidate = Math.max(minEnd, Math.min(maxEnd, ds.origTimelineEndMs + deltaMs))

      if (targets.length > 0) {
        let bestDist = snapThresholdMs + 1
        for (const t of targets) {
          const d = Math.abs(candidate - t)
          if (d < bestDist && t >= minEnd) {
            bestDist = d
            candidate = t
            snappedAt = t
          }
        }
      }

      ds.currentStartMs = ds.origStartMs
      ds.currentEndMs = Math.round(candidate)
    }

    snapGuideMs.value = snappedAt
  }

  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)

    const ds = dragState.value
    dragState.value = null
    snapGuideMs.value = null

    if (!ds || !props.chunk) return

    if (ds.mode === 'move') {
      if (ds.currentStartMs !== ds.origStartMs) {
        const srtSlotDur = Math.max(MIN_CLIP_MS, ds.origEndMs - ds.origStartMs)
        emit('update-entry-timing', {
          chunkIndex: props.chunk.chunk_index,
          entryId: ds.entryId,
          startMs: ds.currentStartMs,
          endMs: ds.currentStartMs + srtSlotDur,
          resized: false
        })
      }
    } else if (ds.mode === 'resize-start') {
      if (ds.currentStartMs !== ds.origStartMs) {
        const finalEndMs = Math.max(ds.currentStartMs + MIN_CLIP_MS, ds.origEndMs)
        emit('update-entry-timing', {
          chunkIndex: props.chunk.chunk_index,
          entryId: ds.entryId,
          startMs: ds.currentStartMs,
          endMs: finalEndMs,
          resized: true
        })
      }
    } else if (ds.mode === 'resize-end') {
      if (ds.currentEndMs !== ds.origTimelineEndMs) {
        emit('update-entry-timing', {
          chunkIndex: props.chunk.chunk_index,
          entryId: ds.entryId,
          startMs: ds.origStartMs,
          endMs: Math.max(ds.origStartMs + MIN_CLIP_MS, ds.currentEndMs),
          resized: true
        })
      }
    }
  }

  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
}
</script>

<style scoped lang="scss">
.audio-timeline-panel {
  flex-shrink: 0;
  background: var(--bg-surface);
  border-top: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  user-select: none;
}

.timeline-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: var(--bg-elevated, rgba(255, 255, 255, 0.03));
  border-bottom: 1px solid var(--border-color);
  min-height: 34px;
  gap: 8px;

  .header-left {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    min-width: 0;

    .collapse-icon {
      color: var(--text-muted);
      transition: transform 0.15s ease;
      &.collapsed {
        transform: rotate(-90deg);
      }
    }

    .timeline-icon {
      color: var(--primary);
    }

    .timeline-title {
      font-size: 12px;
      font-weight: 600;
      color: var(--text-main);
    }

    .srt-badge {
      font-size: 11px;
      font-weight: 600;
      padding: 1px 7px;
      border-radius: 10px;
      background: rgba(99, 102, 241, 0.18);
      color: var(--primary);
      border: 1px solid rgba(99, 102, 241, 0.35);
    }

    .chunk-time {
      font-size: 11px;
      font-family: var(--font-mono);
      color: var(--text-muted);
    }

    .tracks-badge {
      font-size: 11px;
      color: var(--text-dim);
      background: rgba(255, 255, 255, 0.05);
      padding: 1px 6px;
      border-radius: 8px;
    }
  }

  .header-controls {
    display: flex;
    align-items: center;
    gap: 10px;

    .drag-time-pill {
      font-size: 11px;
      font-family: var(--font-mono);
      padding: 2px 8px;
      border-radius: 10px;
      background: var(--primary);
      color: #fff;
      font-weight: 600;
    }

    .zoom-controls {
      display: flex;
      align-items: center;
      gap: 4px;

      .zoom-btn {
        padding: 3px;
        color: var(--text-muted);
        &:hover {
          color: var(--text-main);
        }
      }

      .zoom-slider {
        width: 72px;
        accent-color: var(--primary);
        cursor: pointer;
      }
    }
  }
}

.timeline-body {
  position: relative;
  max-height: 190px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.timeline-empty {
  padding: 20px;
  text-align: center;
  font-size: 12px;
  color: var(--text-dim);
}

.timeline-viewport {
  overflow-x: auto;
  overflow-y: auto;
  max-height: 190px;
  position: relative;
  background: var(--bg-main);
}

.timeline-canvas {
  position: relative;
  min-width: 100%;
}

.timeline-ruler {
  position: sticky;
  top: 0;
  height: 22px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-color);
  cursor: pointer;
  z-index: 4;

  .ruler-tick {
    position: absolute;
    bottom: 0;
    width: 1px;
    height: 5px;
    background: var(--border-color);
    pointer-events: none;

    &.is-major {
      height: 10px;
      background: var(--text-dim);
    }

    .tick-label {
      position: absolute;
      top: -12px;
      left: 3px;
      font-size: 10px;
      font-family: var(--font-mono);
      color: var(--text-muted);
      white-space: nowrap;
    }
  }
}

.tracks-container {
  position: relative;
  width: 100%;
  cursor: pointer;
}

.track-lane {
  position: absolute;
  left: 0;
  right: 0;
  border-bottom: 1px dashed rgba(255, 255, 255, 0.05);
  pointer-events: none;

  .track-label {
    position: sticky;
    left: 4px;
    display: inline-block;
    font-size: 9px;
    font-family: var(--font-mono);
    color: var(--text-dim);
    padding: 2px 4px;
    opacity: 0.65;
  }
}

.snap-guide {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1px;
  background: #f59e0b;
  z-index: 5;
  pointer-events: none;
}

.audio-clip {
  position: absolute;
  border-radius: 5px;
  background: linear-gradient(135deg, rgba(99, 102, 241, 0.85), rgba(79, 70, 229, 0.85));
  border: 1px solid rgba(165, 180, 252, 0.45);
  color: #fff;
  padding: 2px 6px;
  cursor: grab;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  z-index: 2;
  transition: box-shadow 0.12s ease, border-color 0.12s ease;

  &:hover {
    border-color: #c7d2fe;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.4);

    .clip-handle {
      opacity: 1;
    }
  }

  &.is-active {
    border-color: #34d399;
    box-shadow: 0 0 0 1px #34d399;
  }

  &.is-selected {
    border-color: #ffffff;
    box-shadow: 0 0 0 1.5px #ffffff, 0 4px 12px rgba(0, 0, 0, 0.5);
    z-index: 3;

    .clip-handle {
      opacity: 1;
    }
  }

  .clip-handle {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 7px;
    cursor: ew-resize;
    opacity: 0;
    z-index: 4;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: opacity 0.12s ease, background 0.12s ease;

    &::after {
      content: '';
      width: 2px;
      height: 14px;
      border-radius: 1px;
      background: rgba(255, 255, 255, 0.9);
    }

    &:hover {
      background: rgba(255, 255, 255, 0.22);
    }

    &.clip-handle-left {
      left: 0;
      border-top-left-radius: 4px;
      border-bottom-left-radius: 4px;
    }

    &.clip-handle-right {
      right: 0;
      border-top-right-radius: 4px;
      border-bottom-right-radius: 4px;
    }
  }

  &.is-dragging {
    cursor: grabbing;
    opacity: 0.92;
    z-index: 6;
    border-color: #fbbf24;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.55);
  }

  &.no-audio {
    background: rgba(99, 102, 241, 0.18);
    border-style: dashed;
    border-color: rgba(165, 180, 252, 0.4);
    color: var(--text-muted);
  }

  .clip-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    font-size: 10px;
    line-height: 1.1;

    .clip-id {
      font-weight: 700;
      font-family: var(--font-mono);
    }

    .clip-dur {
      font-family: var(--font-mono);
      opacity: 0.85;
    }
  }

  .clip-text {
    font-size: 10px;
    line-height: 1.2;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    opacity: 0.9;
  }
}

.playhead-line {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1.5px;
  background: #ef4444;
  z-index: 7;
  pointer-events: none;

  .playhead-head {
    position: absolute;
    top: -4px;
    left: -4px;
    width: 9px;
    height: 9px;
    background: #ef4444;
    clip-path: polygon(0 0, 100% 0, 50% 100%);
  }
}
</style>
