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

        <button
          class="btn btn-outline btn-sm"
          :disabled="chunks.length === 0"
          @click="toggleAllExpanded"
        >
          {{ allExpanded ? 'Collapse All' : 'Expand All' }}
        </button>
      </div>
    </div>

    <!-- Subtitle Groups Content -->
    <div class="groups-scroll-area">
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
        />
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { Search, Layers } from 'lucide-vue-next'
import type { ChunkMeta } from '../types'
import SubtitleGroup from './SubtitleGroup.vue'

const props = defineProps<{
  chunks: ChunkMeta[]
  projectId: string
}>()

const searchQuery = ref('')
const expandedMap = ref<Record<number, boolean>>({})

watch(() => props.projectId, () => {
  expandedMap.value = {}
})

function isChunkExpanded(chunkIndex: number): boolean {
  if (expandedMap.value[chunkIndex] !== undefined) {
    return expandedMap.value[chunkIndex]
  }
  return true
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
  if (!targetList || targetList.length === 0) return true
  return targetList.some(chunk => isChunkExpanded(chunk.chunk_index))
})

function toggleAllExpanded() {
  const targetState = !allExpanded.value
  const targetList = filteredChunks.value.length > 0 ? filteredChunks.value : props.chunks
  for (const chunk of targetList) {
    expandedMap.value[chunk.chunk_index] = targetState
  }
}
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

  .btn-sm {
    padding: 4px 10px;
    font-size: 11px;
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
