<template>
  <div class="modal-overlay" @click.self="$emit('close')">
    <div class="modal-content export-modal">
      <div class="modal-header">
        <div class="header-title">
          <Download :size="20" class="modal-icon" />
          <h3>Export Dubbed Video</h3>
        </div>
        <button class="btn btn-icon" @click="$emit('close')">
          <X :size="18" />
        </button>
      </div>

      <div class="modal-body">
        <!-- Chunks Readiness Summary -->
        <div class="readiness-summary">
          <div class="summary-item">
            <span class="label">Total Chunks:</span>
            <span class="value">{{ currentProject?.chunks.length || 0 }}</span>
          </div>
          <div class="summary-item">
            <span class="label">Dubbed Audio Ready:</span>
            <span class="value" :class="{ ok: readyChunksCount === totalChunksCount }">
              {{ readyChunksCount }} / {{ totalChunksCount }}
            </span>
          </div>
          <div class="summary-item">
            <span class="label">Background Sound:</span>
            <span class="value" :class="{ ok: includeBackground }">
              {{ includeBackground ? 'Active (Included)' : 'Muted (Excluded)' }}
            </span>
          </div>
        </div>

        <p class="summary-note" v-if="readyChunksCount < totalChunksCount">
          * Missing dubbed chunk audios will be automatically synthesized and aligned before video muxing.
        </p>

        <!-- Background Audio Inclusion Option -->
        <div class="form-group checkbox-group">
          <label class="checkbox-label">
            <input type="checkbox" v-model="includeBackground" />
            <span class="checkbox-title">Combine Background Sound</span>
          </label>
          <span class="form-hint" v-if="includeBackground">
            ✓ Background sound will be combined with dubbed audio into the final exported video.
          </span>
          <span class="form-hint muted-hint" v-else>
            ✕ Background is muted: exported video will only include dubbed audio without background sound.
          </span>
        </div>

        <!-- Output Folder Input -->
        <div class="form-group">
          <label class="form-label">Output Folder (Folder Selector)</label>
          <div class="folder-picker-row">
            <input
              v-model="outputDir"
              class="input-field folder-input"
              placeholder="e.g. D:/movies-dubber/exports or C:/Users/..."
            />
            <button class="btn btn-secondary" @click="browseFolder" title="Browse for folder">
              <Folder :size="16" />
              Browse...
            </button>
          </div>
        </div>

        <!-- Output Filename Input -->
        <div class="form-group">
          <label class="form-label">Output Filename</label>
          <input
            v-model="outputFilename"
            class="input-field"
            placeholder="video_dubbed.mp4"
          />
        </div>

        <!-- Progress or Success Message -->
        <div v-if="isExporting" class="export-progress">
          <Loader2 :size="24" class="spin progress-icon" />
          <div class="progress-text">
            <strong>Exporting Dubbed Video...</strong>
            <span>Creating dubbed chunk audios & combining into original video...</span>
          </div>
        </div>

        <div v-if="exportedFilePath" class="export-success">
          <CheckCircle2 :size="24" class="success-icon" />
          <div class="success-text">
            <strong>Export Completed Successfully!</strong>
            <span class="file-path" :title="exportedFilePath">{{ exportedFilePath }}</span>
          </div>
          <button class="btn btn-secondary btn-sm" @click="openExportFolder">
            <ExternalLink :size="14" />
            Open Folder
          </button>
        </div>

        <div v-if="exportError" class="export-error">
          <AlertCircle :size="20" class="error-icon" />
          <span>{{ exportError }}</span>
        </div>
      </div>

      <div class="modal-footer">
        <button class="btn btn-secondary" :disabled="isExporting" @click="$emit('close')">
          Cancel
        </button>
        <button
          class="btn btn-primary"
          :disabled="isExporting || !outputDir.trim()"
          @click="startExport"
        >
          <Download v-if="!isExporting" :size="16" />
          <Loader2 v-else :size="16" class="spin" />
          <span>{{ isExporting ? 'Exporting...' : 'Start Export' }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import {
  Download,
  X,
  Folder,
  Loader2,
  CheckCircle2,
  AlertCircle,
  ExternalLink
} from 'lucide-vue-next'
import { useProject } from '../composables/useProject'
import { useVideoPlayer } from '../composables/useVideoPlayer'

const emit = defineEmits(['close'])

const { currentProject, exportVideo } = useProject()
const { isMuteBackground } = useVideoPlayer()

const defaultDir = computed(() => {
  if (currentProject.value?.id) {
    return `D:/movies-dubber/${currentProject.value.id}/exports`
  }
  return 'D:/movies-dubber/exports'
})

const outputDir = ref(defaultDir.value)
const outputFilename = ref(`${currentProject.value?.name || 'video'}_dubbed.mp4`)
const includeBackground = ref(!isMuteBackground.value)
const isExporting = ref(false)
const exportError = ref<string | null>(null)
const exportedFilePath = ref<string | null>(null)

// Synchronize video player background mute status when user toggles in export modal
watch(includeBackground, (included) => {
  isMuteBackground.value = !included
})

const totalChunksCount = computed(() => currentProject.value?.chunks.length || 0)
const readyChunksCount = computed(() => {
  return currentProject.value?.chunks.filter(c => c.has_dubbed_audio).length || 0
})

async function browseFolder() {
  if (window.electronAPI?.selectDirectoryDialog) {
    const selected = await window.electronAPI.selectDirectoryDialog()
    if (selected) {
      outputDir.value = selected
    }
  }
}

async function startExport() {
  if (!outputDir.value.trim()) return
  isExporting.value = true
  exportError.value = null
  exportedFilePath.value = null

  try {
    const result = await exportVideo(outputDir.value, outputFilename.value, includeBackground.value)
    if (result) {
      exportedFilePath.value = result
    }
  } catch (err: any) {
    exportError.value = err.message || 'Export failed'
  } finally {
    isExporting.value = false
  }
}

async function openExportFolder() {
  if (exportedFilePath.value && window.electronAPI?.openFolder) {
    await window.electronAPI.openFolder(outputDir.value)
  }
}
</script>

<style scoped lang="scss">
.export-modal {
  max-width: 580px;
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
      color: var(--accent);
    }

    h3 {
      font-size: 16px;
      font-weight: 600;
    }
  }
}

.modal-body {
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.readiness-summary {
  display: flex;
  gap: 20px;
  background: var(--bg-card);
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-color);

  .summary-item {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;

    .label {
      color: var(--text-dim);
    }

    .value {
      font-weight: 600;
      color: #cbd5e1;

      &.ok {
        color: var(--success);
      }
    }
  }
}

.summary-note {
  font-size: 11px;
  color: #a5b4fc;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;

  &.checkbox-group {
    background: var(--bg-card);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    padding: 10px 14px;
    gap: 4px;

    .checkbox-label {
      display: flex;
      align-items: center;
      gap: 10px;
      cursor: pointer;
      user-select: none;

      input[type="checkbox"] {
        cursor: pointer;
        width: 16px;
        height: 16px;
        accent-color: var(--primary);
      }

      .checkbox-title {
        font-size: 13px;
        font-weight: 500;
        color: #f1f5f9;
      }
    }

    .form-hint {
      font-size: 11px;
      color: #34d399;
      margin-left: 26px;

      &.muted-hint {
        color: var(--text-dim);
      }
    }
  }

  .form-label {
    font-size: 12px;
    font-weight: 500;
    color: var(--text-muted);
  }

  .folder-picker-row {
    display: flex;
    gap: 8px;

    .folder-input {
      flex: 1;
    }
  }
}

.export-progress {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 14px;
  background: rgba(99, 102, 241, 0.1);
  border: 1px solid rgba(99, 102, 241, 0.3);
  border-radius: var(--radius-sm);

  .progress-icon {
    color: var(--primary);
  }

  .progress-text {
    display: flex;
    flex-direction: column;
    gap: 2px;

    strong {
      font-size: 13px;
      color: #e0e7ff;
    }

    span {
      font-size: 11px;
      color: var(--text-dim);
    }
  }
}

.export-success {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  background: rgba(16, 185, 129, 0.1);
  border: 1px solid rgba(16, 185, 129, 0.3);
  border-radius: var(--radius-sm);

  .success-icon {
    color: var(--success);
    flex-shrink: 0;
  }

  .success-text {
    display: flex;
    flex-direction: column;
    gap: 2px;
    flex: 1;
    overflow: hidden;

    strong {
      font-size: 13px;
      color: #a7f3d0;
    }

    .file-path {
      font-size: 11px;
      font-family: var(--font-mono);
      color: #6ee7b7;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
  }
}

.export-error {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  background: rgba(239, 68, 68, 0.1);
  border: 1px solid rgba(239, 68, 68, 0.3);
  border-radius: var(--radius-sm);
  color: #fca5a5;
  font-size: 12px;

  .error-icon {
    flex-shrink: 0;
  }
}

.modal-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 12px 18px;
  border-top: 1px solid var(--border-color);
  background: rgba(15, 23, 42, 0.4);
}
</style>
