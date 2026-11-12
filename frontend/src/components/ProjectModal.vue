<template>
  <div class="modal-overlay" @click.self="$emit('close')">
    <div class="modal-content project-modal">
      <div class="modal-header">
        <div class="header-title">
          <FolderOpen :size="20" class="modal-icon" />
          <h3>Project Manager</h3>
        </div>
        <button class="btn btn-icon" @click="$emit('close')">
          <X :size="18" />
        </button>
      </div>

      <!-- Quick New Project Banner -->
      <div class="new-project-banner">
        <div class="banner-text">
          <strong>Create New Project</strong>
          <span>Select any video file to extract audio and begin dubbing</span>
        </div>
        <button class="btn btn-primary" @click="$emit('select-video')">
          <Plus :size="16" />
          Select Video
        </button>
      </div>

      <!-- Projects List Header -->
      <div class="list-title-bar">
        <h4>Available Projects in <code>D:/movies-dubber/</code></h4>
        <button class="btn btn-icon" title="Refresh List" @click="refreshProjectList">
          <RotateCw :size="14" />
        </button>
      </div>

      <!-- Project List Body -->
      <div class="modal-body">
        <div v-if="projectList.length === 0" class="empty-list">
          <Inbox :size="40" class="empty-icon" />
          <p>No projects found in <code>D:/movies-dubber/</code></p>
          <span>Create a new project by clicking "Select Video" above.</span>
        </div>

        <div v-else class="project-items">
          <div
            v-for="item in projectList"
            :key="item.id"
            class="project-item-card"
            :class="{ active: currentProject?.id === item.id }"
          >
            <div class="item-info">
              <div class="item-name-row">
                <span class="project-title">{{ item.name }}</span>
                <span v-if="currentProject?.id === item.id" class="current-badge">Currently Open</span>
              </div>
              <div class="item-meta">
                <span class="meta-tag">{{ item.total_chunks }} chunks</span>
                <span class="meta-tag">{{ formatTime(item.video_duration) }}</span>
                <span class="meta-path" :title="item.original_video_path">{{ item.original_video_path }}</span>
              </div>
            </div>

            <div class="item-actions">
              <button
                class="btn btn-secondary btn-sm"
                @click="onOpen(item.id)"
                :disabled="currentProject?.id === item.id"
              >
                <FolderOpen :size="14" />
                <span>Open</span>
              </button>

              <button
                class="btn btn-danger btn-icon"
                title="Delete Project and free disk space"
                @click="onDelete(item.id)"
              >
                <Trash2 :size="14" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <div class="modal-footer">
        <span class="folder-hint">Projects stored at: <code>D:/movies-dubber</code></span>
        <button class="btn btn-secondary" @click="$emit('close')">Close</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import {
  FolderOpen,
  X,
  Plus,
  RotateCw,
  Inbox,
  Trash2
} from 'lucide-vue-next'
import { useProject } from '../composables/useProject'
import { useVideoPlayer } from '../composables/useVideoPlayer'

const emit = defineEmits(['close', 'select-video'])

const {
  currentProject,
  projectList,
  refreshProjectList,
  openProject,
  deleteProject
} = useProject()
const { formatTime } = useVideoPlayer()

onMounted(() => {
  refreshProjectList()
})

async function onOpen(projectId: string) {
  await openProject(projectId)
  emit('close')
}

async function onDelete(projectId: string) {
  if (confirm(`Are you sure you want to delete project "${projectId}"? This will delete all chunks and dubbed audio to free up disk space.`)) {
    await deleteProject(projectId)
  }
}
</script>

<style scoped lang="scss">
.project-modal {
  max-width: 680px;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px;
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

.new-project-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 18px;
  background: linear-gradient(90deg, rgba(59, 130, 246, 0.14) 0%, rgba(56, 189, 248, 0.08) 100%);
  border-bottom: 1px solid var(--border-color);

  .banner-text {
    display: flex;
    flex-direction: column;
    gap: 2px;

    strong {
      font-size: 13px;
      color: #dbeafe;
    }

    span {
      font-size: 11px;
      color: var(--text-dim);
    }
  }
}

.list-title-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 18px 4px 18px;

  h4 {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-muted);

    code {
      font-family: var(--font-mono);
      color: var(--accent);
    }
  }
}

.modal-body {
  padding: 10px 18px;
  overflow-y: auto;
  max-height: 400px;
}

.empty-list {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 40px 16px;
  color: var(--text-dim);
  text-align: center;

  .empty-icon {
    opacity: 0.3;
  }

  p {
    font-size: 13px;
    color: var(--text-muted);
  }

  span {
    font-size: 11px;
  }
}

.project-items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.project-item-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  transition: all 0.15s;

  &:hover {
    border-color: #3f424a;
    background: var(--bg-card-hover);
  }

  &.active {
    border-color: var(--primary);
    background: rgba(59, 130, 246, 0.08);
  }
}

.item-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
  overflow: hidden;
  margin-right: 12px;

  .item-name-row {
    display: flex;
    align-items: center;
    gap: 8px;

    .project-title {
      font-weight: 600;
      font-size: 13px;
      color: var(--text-main);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .current-badge {
      font-size: 10px;
      padding: 1px 6px;
      border-radius: 4px;
      background: rgba(59, 130, 246, 0.2);
      color: #93c5fd;
      white-space: nowrap;
    }
  }

  .item-meta {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;

    .meta-tag {
      background: rgba(20, 21, 24, 0.7);
      padding: 1px 6px;
      border-radius: 4px;
      color: var(--text-dim);
      font-family: var(--font-mono);
    }

    .meta-path {
      color: var(--text-dim);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 250px;
    }
  }
}

.item-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;

  .btn-sm {
    padding: 5px 10px;
    font-size: 12px;
  }
}

.modal-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 18px;
  border-top: 1px solid var(--border-color);
  background: rgba(20, 21, 24, 0.5);

  .folder-hint {
    font-size: 11px;
    color: var(--text-dim);

    code {
      color: var(--text-muted);
    }
  }
}
</style>
