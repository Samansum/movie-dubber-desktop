<template>
  <header class="header-bar">
    <div class="brand">
      <div class="logo-icon">
        <Film :size="18" />
      </div>
      <div class="brand-text">
        <span class="app-title">Video Dubber</span>
        <span class="status-indicator" :class="{ online: isHealthy }">
          <span class="dot"></span>
          {{ isHealthy ? 'Ready' : 'Connecting...' }}
        </span>
      </div>
    </div>

    <!-- Active Project Badge -->
    <div v-if="currentProject" class="project-badge">
      <Video :size="15" class="badge-icon" />
      <span class="project-name" :title="currentProject.name">{{ currentProject.name }}</span>
      <span class="project-chunks">{{ currentProject.total_chunks }} chunks</span>
      <span class="project-duration">{{ formatTime(currentProject.video_duration) }}</span>
    </div>
    <div v-else class="project-badge empty">
      <span>No project loaded</span>
    </div>

    <!-- Main Actions -->
    <div class="actions">
      <button class="btn btn-secondary" @click="$emit('open-projects')">
        <FolderOpen :size="16" />
        <span>Open Project</span>
      </button>

      <button class="btn btn-primary" @click="$emit('new-project')">
        <Plus :size="16" />
        <span>New Project</span>
      </button>

      <button
        class="btn btn-secondary export-btn"
        :disabled="!currentProject"
        @click="$emit('open-export')"
      >
        <Download :size="16" />
        <span>Export</span>
      </button>

      <button class="btn btn-icon" title="Settings" @click="$emit('open-settings')">
        <Settings :size="17" />
      </button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import {
  Film,
  Video,
  FolderOpen,
  Plus,
  Download,
  Settings
} from 'lucide-vue-next'
import { useProject } from '../composables/useProject'
import { useVideoPlayer } from '../composables/useVideoPlayer'
import { api } from '../api/client'

defineEmits(['new-project', 'open-projects', 'open-export', 'open-settings'])

const { currentProject } = useProject()
const { formatTime } = useVideoPlayer()
const isHealthy = ref(false)

onMounted(async () => {
  isHealthy.value = await api.checkHealth()
  setInterval(async () => {
    isHealthy.value = await api.checkHealth()
  }, 5000)
})
</script>

<style scoped lang="scss">
.header-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 54px;
  padding: 0 16px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-color);
  flex-shrink: 0;
  gap: 16px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;

  .logo-icon {
    width: 32px;
    height: 32px;
    border-radius: var(--radius-sm);
    background: linear-gradient(135deg, var(--primary) 0%, #a855f7 100%);
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    box-shadow: 0 2px 8px var(--primary-glow);
  }

  .brand-text {
    display: flex;
    flex-direction: column;
    gap: 1px;

    .app-title {
      font-weight: 700;
      font-size: 14px;
      letter-spacing: -0.3px;
    }

    .status-indicator {
      display: flex;
      align-items: center;
      gap: 5px;
      font-size: 10px;
      color: var(--text-dim);

      .dot {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--danger);
      }

      &.online {
        color: var(--success);
        .dot {
          background: var(--success);
          box-shadow: 0 0 6px rgba(16, 185, 129, 0.6);
        }
      }
    }
  }
}

.project-badge {
  display: flex;
  align-items: center;
  gap: 8px;
  background: rgba(30, 41, 59, 0.6);
  border: 1px solid var(--border-color);
  padding: 4px 12px;
  border-radius: 20px;
  font-size: 12px;
  max-width: 420px;

  .badge-icon {
    color: var(--accent);
    flex-shrink: 0;
  }

  .project-name {
    font-weight: 600;
    color: var(--text-main);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .project-chunks {
    background: rgba(99, 102, 241, 0.15);
    color: #a5b4fc;
    padding: 1px 7px;
    border-radius: 10px;
    font-size: 11px;
    white-space: nowrap;
  }

  .project-duration {
    font-family: var(--font-mono);
    color: var(--text-muted);
    font-size: 11px;
    white-space: nowrap;
  }

  &.empty {
    color: var(--text-dim);
    font-style: italic;
  }
}

.actions {
  display: flex;
  align-items: center;
  gap: 10px;

  .export-btn {
    border-color: rgba(56, 189, 248, 0.3);
    color: #bae6fd;

    &:hover:not(:disabled) {
      background: rgba(56, 189, 248, 0.12);
      border-color: var(--accent);
    }
  }
}
</style>
