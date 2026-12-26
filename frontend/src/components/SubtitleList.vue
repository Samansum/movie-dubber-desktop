<template>
  <div class="subtitle-list-container">
    <!-- List Toolbar -->
    <div class="subtitles-toolbar">
      <div class="toolbar-left">
        <h3 class="panel-title">Subtitle Groups</h3>
        <span class="count-badge" v-if="chunks.length > 0">{{ chunks.length }} Groups</span>
      </div>

      <div class="toolbar-right">
        <!-- Search filter -->
        <div class="search-box">
          <Search :size="14" class="search-icon" />
          <input
            v-model="searchQuery"
            class="search-input"
            placeholder="Search subtitles..."
          />
        </div>

        <!-- Auto scroll toggle -->
        <button
          type="button"
          class="autoscroll-toggle-btn"
          :class="{ active: autoScrollEnabled }"
          :title="autoScrollEnabled ? 'Auto scroll: Enabled (click to disable)' : 'Auto scroll: Disabled (click to enable)'"
          @click="autoScrollEnabled = !autoScrollEnabled"
        >
          <span class="toggle-track">
            <span class="toggle-thumb"></span>
          </span>
          <span class="toggle-text">Scroll</span>
        </button>

        <button
          class="btn btn-outline btn-sm"
          :disabled="chunks.length === 0"
          @click="toggleAllExpanded"
        >
          {{ allExpanded ? 'Collapse All' : 'Expand All' }}
        </button>

        <!-- Refresh SRTs button -->
        <button
          class="btn btn-outline btn-sm refresh-srts-btn"
          :disabled="!projectId || isRefreshingSrts"
          :title="!projectId ? 'No project loaded' : 'Reload SRT files from disk'"
          @click="handleRefreshSrts"
        >
          <RefreshCw :size="12" :class="{ spin: isRefreshingSrts }" />
          <span>Refresh</span>
        </button>

        <!-- Clear cache button -->
        <button
          class="btn btn-outline btn-sm clear-cache-btn"
          :disabled="!projectId || isAudioProcessing || isClearingCache"
          :title="!projectId ? 'No project loaded' : isAudioProcessing ? 'Audio processing in progress (disabled)' : 'Remove all temporary files and generated TTS audio cache in this project'"
          @click="handleClearCache"
        >
          <Loader2 v-if="isClearingCache" :size="12" class="spin" />
          <Trash2 v-else :size="12" />
          <span>Cache</span>
        </button>
      </div>
    </div>

    <!-- Subtitle Groups Content -->
    <div class="groups-scroll-area" ref="scrollContainerRef">
      <div v-if="chunks.length === 0" class="no-chunks-placeholder">
        <Layers :size="40" class="placeholder-icon" />
        <p>No subtitle groups available</p>
        <span>Load a video to extract audio and generate chunks</span>
      </div>

      <template v-else>
        <SubtitleGroup
          v-for="chunk in filteredChunks"
          :key="chunk.chunk_index"
          :chunk="chunk"
          :project-id="projectId"
          :expanded="isChunkExpanded(chunk.chunk_index)"
          @toggle-expand="toggleChunk(chunk.chunk_index)"
          @play-chunk-at-time="onPlayChunkAtTime"
        />
      </template>
    </div>

    <!-- Audio Timeline (pinned below Subtitle Groups, unaffected by group scroll) -->
    <AudioTimeline
      :chunk="activeTimelineChunk"
      :current-time="currentTime"
      :is-playing="isPlaying"
      :active-entry-id="activeEntryId"
      @seek-video="onTimelineSeekVideo"
      @update-entry-timing="onTimelineUpdateEntryTiming"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onUnmounted } from 'vue'
import { Search, Layers, Trash2, Loader2, RefreshCw } from 'lucide-vue-next'
import type { ChunkMeta } from '../types'
import SubtitleGroup from './SubtitleGroup.vue'
import AudioTimeline from './AudioTimeline.vue'
import { useVideoPlayer } from '../composables/useVideoPlayer'
import { useProject } from '../composables/useProject'

const props = defineProps<{
  chunks: ChunkMeta[]
  projectId: string
}>()

const { currentTime, isPlaying, seekTo } = useVideoPlayer()
const {
  isAudioProcessing,
  isClearingCache,
  isRefreshingSrts,
  clearCache,
  refreshSrts,
  saveChunkEntries
} = useProject()

async function handleRefreshSrts() {
  if (!props.projectId || isRefreshingSrts.value) return
  try {
    await refreshSrts()
  } catch (err: any) {
    alert(`Failed to refresh SRT files: ${err?.message || err}`)
  }
}

async function handleClearCache() {
  if (!props.projectId || isAudioProcessing.value || isClearingCache.value) return
  if (!confirm('Are you sure you want to clear cache? This will delete all temporary files and generated TTS audio in temp/ and tts/.')) {
    return
  }
  try {
    const res = await clearCache()
    if (res) {
      console.log(`Cache cleared: ${res.deleted_files} files deleted (${(res.freed_bytes / (1024 * 1024)).toFixed(1)} MB freed)`)
    }
  } catch (err: any) {
    alert(`Failed to clear cache: ${err?.message || err}`)
  }
}

const searchQuery = ref('')
const autoScrollEnabled = ref(true)
const expandedMap = ref<Record<number, boolean>>({})
const scrollContainerRef = ref<HTMLElement | null>(null)
let scrollRafId: number | null = null

// When project changes or opens, collapse all groups
watch(() => props.projectId, () => {
  expandedMap.value = {}
})

function isChunkExpanded(chunkIndex: number): boolean {
  return !!expandedMap.value[chunkIndex]
}

function toggleChunk(chunkIndex: number) {
  expandedMap.value[chunkIndex] = !isChunkExpanded(chunkIndex)
}

const filteredChunks = computed(() => {
  if (!searchQuery.value.trim()) return props.chunks
  const query = searchQuery.value.toLowerCase()
  return props.chunks.filter(chunk => {
    // Check subtitle group number
    if (`srt ${chunk.subtitle_num}`.includes(query)) return true
    // Check entries text
    return chunk.entries?.some(e => e.text.toLowerCase().includes(query))
  })
})

const allExpanded = computed(() => {
  const targetList = filteredChunks.value.length > 0 ? filteredChunks.value : props.chunks
  if (!targetList || targetList.length === 0) return false
  return targetList.some(chunk => isChunkExpanded(chunk.chunk_index))
})

function toggleAllExpanded() {
  const targetState = !allExpanded.value
  const targetList = filteredChunks.value.length > 0 ? filteredChunks.value : props.chunks
  for (const chunk of targetList) {
    expandedMap.value[chunk.chunk_index] = targetState
  }
}

// Current playing chunk index based on timeline time
const currentPlayingChunkIndex = computed(() => {
  if (!props.chunks || props.chunks.length === 0) return -1
  const time = currentTime.value
  const found = props.chunks.find((c, idx) => {
    if (idx === props.chunks.length - 1) {
      return time >= c.start_time && (time <= c.end_time || time <= c.end_time + 0.05)
    }
    return time >= c.start_time && time < c.end_time
  })
  return found ? found.chunk_index : -1
})

// Current active subtitle entry ID within the current chunk
const activeEntryId = computed<number | null>(() => {
  if (currentPlayingChunkIndex.value === -1 || !props.chunks) return null
  const chunk = props.chunks.find(c => c.chunk_index === currentPlayingChunkIndex.value)
  if (!chunk || !chunk.entries) return null
  const relTimeMs = (currentTime.value - chunk.start_time) * 1000
  const active = chunk.entries.find(e => relTimeMs >= e.start_ms && relTimeMs <= e.end_ms)
  return active ? active.id : null
})

// Active chunk for Audio Timeline: switches automatically to whichever SRT group playhead is in
const activeTimelineChunk = computed<ChunkMeta | null>(() => {
  if (!props.chunks || props.chunks.length === 0) return null
  if (currentPlayingChunkIndex.value !== -1) {
    return props.chunks.find(c => c.chunk_index === currentPlayingChunkIndex.value) || props.chunks[0]
  }
  const last = props.chunks[props.chunks.length - 1]
  if (last && currentTime.value > last.end_time) {
    return last
  }
  return props.chunks[0]
})

function msToSrtString(ms: number): string {
  const safe = Math.max(0, Math.round(ms))
  const hours = Math.floor(safe / 3600000)
  const mins = Math.floor((safe % 3600000) / 60000)
  const secs = Math.floor((safe % 60000) / 1000)
  const millis = safe % 1000
  return `${String(hours).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')},${String(millis).padStart(3, '0')}`
}

function onTimelineSeekVideo(timeSeconds: number) {
  seekTo(timeSeconds)
}

async function onTimelineUpdateEntryTiming(payload: {
  chunkIndex: number
  entryId: number
  startMs: number
  endMs: number
  resized?: boolean
}) {
  const chunk = props.chunks.find(c => c.chunk_index === payload.chunkIndex)
  if (!chunk || !chunk.entries) return

  const updatedEntries = chunk.entries.map(e => {
    if (e.id !== payload.entryId) return e
    return {
      ...e,
      start_ms: payload.startMs,
      end_ms: payload.endMs,
      start: msToSrtString(payload.startMs),
      end: msToSrtString(payload.endMs),
      ...(payload.resized ? { audio_duration_ms: Math.max(100, payload.endMs - payload.startMs) } : {})
    }
  })

  chunk.entries = updatedEntries
  try {
    await saveChunkEntries(payload.chunkIndex, updatedEntries, true)
  } catch (err) {
    console.error('Failed to save timeline timing update:', err)
  }
}

// Unique key for the selected entry across the whole project
const activeEntryKey = computed(() => {
  if (currentPlayingChunkIndex.value === -1 || activeEntryId.value === null) return null
  return `${currentPlayingChunkIndex.value}_${activeEntryId.value}`
})

// If moved from one srt group to next group while playing:
// auto collapse previous srt group and expand next group where playing timeline reached it
watch(currentPlayingChunkIndex, (newChunkIdx, oldChunkIdx) => {
  if (newChunkIdx === -1) return

  if (isPlaying.value) {
    if (oldChunkIdx !== undefined && oldChunkIdx !== -1 && oldChunkIdx !== newChunkIdx) {
      expandedMap.value[oldChunkIdx] = false
    }
    expandedMap.value[newChunkIdx] = true

    if (autoScrollEnabled.value) {
      nextTick(() => {
        if (!autoScrollEnabled.value) return
        if (activeEntryId.value !== null) {
          scrollToActiveEntry()
        } else {
          scrollToGroup(newChunkIdx)
        }
      })
    }
  }
})

// When video playback starts, expand the group at current timeline position
watch(isPlaying, (playing) => {
  if (playing && currentPlayingChunkIndex.value !== -1) {
    expandedMap.value[currentPlayingChunkIndex.value] = true
    if (autoScrollEnabled.value) {
      nextTick(() => {
        if (!autoScrollEnabled.value) return
        if (activeEntryId.value !== null) {
          scrollToActiveEntry()
        } else {
          scrollToGroup(currentPlayingChunkIndex.value)
        }
      })
    }
  }
})

// When selected srt entry changed from one to another: autoscroll to center if enabled
watch(activeEntryKey, (newKey, oldKey) => {
  if (newKey && newKey !== oldKey && autoScrollEnabled.value) {
    scrollToActiveEntry()
  }
})

// Catch-up scroll when auto scroll is re-enabled by the user
watch(autoScrollEnabled, (enabled) => {
  if (enabled && activeEntryId.value !== null) {
    scrollToActiveEntry()
  }
})

function onPlayChunkAtTime(chunkIndex: number) {
  for (const key of Object.keys(expandedMap.value)) {
    if (Number(key) !== chunkIndex) {
      expandedMap.value[Number(key)] = false
    }
  }
  expandedMap.value[chunkIndex] = true
  if (autoScrollEnabled.value) {
    nextTick(() => {
      if (autoScrollEnabled.value) {
        scrollToGroup(chunkIndex)
      }
    })
  }
}

// Autoscroll the active SRT entry to the vertical center of the scroll container
async function scrollToActiveEntry(retryCount = 0) {
  if (!autoScrollEnabled.value) return

  if (scrollRafId !== null) {
    cancelAnimationFrame(scrollRafId)
    scrollRafId = null
  }

  await nextTick()
  if (!autoScrollEnabled.value) return

  scrollRafId = requestAnimationFrame(() => {
    scrollRafId = null
    if (!autoScrollEnabled.value) return
    const container = scrollContainerRef.value
    if (!container) return

    const activeRow = container.querySelector('.srt-row.is-active') as HTMLElement | null
    if (activeRow && activeRow.offsetHeight > 0) {
      const containerRect = container.getBoundingClientRect()
      const rowRect = activeRow.getBoundingClientRect()
      const currentScrollTop = container.scrollTop
      const rowRelativeTop = rowRect.top - containerRect.top
      const targetScrollTop = currentScrollTop + rowRelativeTop - (containerRect.height / 2) + (rowRect.height / 2)

      if (Math.abs(currentScrollTop - targetScrollTop) > 4) {
        container.scrollTo({
          top: Math.max(0, targetScrollTop),
          behavior: 'smooth'
        })
      }
    } else if (retryCount < 4 && autoScrollEnabled.value) {
      // Retry in case DOM layout is recalculating after group expansion
      setTimeout(() => {
        if (autoScrollEnabled.value) {
          scrollToActiveEntry(retryCount + 1)
        }
      }, 40)
    }
  })
}

// Scroll a specific group into view if no entry is active yet
async function scrollToGroup(chunkIndex: number) {
  if (!autoScrollEnabled.value) return

  await nextTick()
  if (!autoScrollEnabled.value) return

  requestAnimationFrame(() => {
    if (!autoScrollEnabled.value) return
    const container = scrollContainerRef.value
    if (!container) return
    const groupEl = container.querySelector(`[data-chunk-index="${chunkIndex}"]`) as HTMLElement | null
    if (groupEl) {
      const containerRect = container.getBoundingClientRect()
      const groupRect = groupEl.getBoundingClientRect()
      const currentScrollTop = container.scrollTop
      const groupRelativeTop = groupRect.top - containerRect.top
      const targetScrollTop = currentScrollTop + groupRelativeTop - 16

      if (Math.abs(currentScrollTop - targetScrollTop) > 4) {
        container.scrollTo({
          top: Math.max(0, targetScrollTop),
          behavior: 'smooth'
        })
      }
    }
  })
}

onUnmounted(() => {
  if (scrollRafId !== null) {
    cancelAnimationFrame(scrollRafId)
    scrollRafId = null
  }
})
</script>

<style scoped lang="scss">
.subtitle-list-container {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--bg-surface);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-color);
  overflow: hidden;
}

.subtitles-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: rgba(20, 21, 24, 0.95);
  border-bottom: 1px solid var(--border-color);
  gap: 12px;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 8px;

  .panel-title {
    font-size: 14px;
    font-weight: 600;
  }

  .count-badge {
    background: rgba(59, 130, 246, 0.15);
    color: #93c5fd;
    font-size: 11px;
    padding: 1px 7px;
    border-radius: 10px;
  }
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;

  .search-box {
    position: relative;
    display: flex;
    align-items: center;

    .search-icon {
      position: absolute;
      left: 8px;
      color: var(--text-dim);
      pointer-events: none;
    }

    .search-input {
      background: rgba(28, 29, 33, 0.7);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      padding: 5px 8px 5px 28px;
      font-size: 12px;
      color: var(--text-main);
      width: 160px;
      outline: none;
      transition: all 0.15s;

      &:focus {
        width: 200px;
        border-color: var(--primary);
      }
    }
  }

  .autoscroll-toggle-btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 8px;
    background: rgba(28, 29, 33, 0.7);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    cursor: pointer;
    user-select: none;
    font-size: 11px;
    color: var(--text-muted);
    outline: none;
    transition: all 0.15s ease;

    &:hover {
      background: rgba(37, 39, 44, 0.9);
      border-color: #3f424a;
      color: var(--text-main);
    }

    &.active {
      border-color: rgba(59, 130, 246, 0.45);
      background: rgba(59, 130, 246, 0.08);
      color: #93c5fd;

      .toggle-track {
        background: var(--primary);
        box-shadow: 0 0 6px var(--primary-glow);

        .toggle-thumb {
          transform: translateX(11px);
          background: #ffffff;
        }
      }
    }

    .toggle-track {
      width: 24px;
      height: 13px;
      background: #373a40;
      border-radius: 7px;
      position: relative;
      transition: background 0.2s ease, box-shadow 0.2s ease;
      flex-shrink: 0;

      .toggle-thumb {
        width: 9px;
        height: 9px;
        background: #9ca3af;
        border-radius: 50%;
        position: absolute;
        top: 2px;
        left: 2px;
        transition: transform 0.2s cubic-bezier(0.4, 0, 0.2, 1), background 0.2s ease;
      }
    }

    .toggle-text {
      font-size: 11px;
      font-weight: 500;
      white-space: nowrap;
    }
  }

  .btn-sm {
    padding: 4px 10px;
    font-size: 11px;
  }

  .refresh-srts-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-muted);
    transition: all 0.15s ease;

    &:hover:not(:disabled) {
      color: var(--text-main);
      border-color: #3f424a;
      background: rgba(37, 39, 44, 0.9);
    }

    &:disabled {
      opacity: 0.45;
      cursor: not-allowed;
    }
  }

  .clear-cache-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text-muted);
    transition: all 0.15s ease;

    &:hover:not(:disabled) {
      color: #ef4444;
      border-color: rgba(239, 68, 68, 0.4);
      background: rgba(239, 68, 68, 0.08);
    }

    &:disabled {
      opacity: 0.45;
      cursor: not-allowed;
    }
  }
}

.groups-scroll-area {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
}

.no-chunks-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 250px;
  color: var(--text-dim);
  text-align: center;

  .placeholder-icon {
    opacity: 0.3;
  }

  p {
    font-weight: 500;
    color: var(--text-muted);
  }

  span {
    font-size: 12px;
  }
}
</style>
