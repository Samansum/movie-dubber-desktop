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

        <button class="btn btn-outline btn-sm" @click="toggleAllExpanded">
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
          :initially-expanded="allExpanded"
        />
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { Search, Layers } from 'lucide-vue-next'
import type { ChunkMeta } from '../types'
import SubtitleGroup from './SubtitleGroup.vue'

const props = defineProps<{
  chunks: ChunkMeta[]
  projectId: string
}>()

const searchQuery = ref('')
const allExpanded = ref(true)

function toggleAllExpanded() {
  allExpanded.value = !allExpanded.value
}

const filteredChunks = computed(() => {
  if (!searchQuery.value.trim()) return props.chunks
  const query = searchQuery.value.toLowerCase()
  return props.chunks.filter(chunk => {
    // Check subtitle group number
    if (`subtitle ${chunk.subtitle_num}`.includes(query)) return true
    // Check entries text
    return chunk.entries?.some(e => e.text.toLowerCase().includes(query))
  })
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
  background: rgba(15, 23, 42, 0.95);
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
    background: rgba(99, 102, 241, 0.15);
    color: #a5b4fc;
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
      background: rgba(30, 41, 59, 0.6);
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
