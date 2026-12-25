<template>
  <div class="app-layout">
    <!-- Top Navigation Header -->
    <HeaderBar
      @new-project="onNewProject"
      @open-projects="showProjectsModal = true"
      @open-export="showExportModal = true"
      @open-settings="showSettingsModal = true"
    />

    <!-- Main Workspace -->
    <main class="main-workspace">
      <!-- If No Project Loaded: Welcome Screen -->
      <div v-if="!currentProject" class="welcome-screen">
        <div class="welcome-card">
          <div class="welcome-icon-box">
            <Sparkles :size="36" />
          </div>
          <h2>Video Dubber Studio</h2>
          <p>
            Automated video dubbing with Gemini AI transcription & translation,
            silence-aligned audio chunking, and edge-tts neural voice synthesis.
          </p>

          <div class="welcome-actions">
            <button class="btn btn-primary btn-lg" @click="onNewProject">
              <Plus :size="18" />
              <span>Load Video to Dub</span>
            </button>
            <button class="btn btn-secondary btn-lg" @click="showProjectsModal = true">
              <FolderOpen :size="18" />
              <span>Open Existing Project</span>
            </button>
          </div>

          <div class="project-path-note">
            Projects are organized under <code>D:/movies-dubber/</code>
          </div>
        </div>
      </div>

      <!-- Active Project Workspace: 2-Column Split View -->
      <div v-else class="project-workspace">
        <!-- Left: Video Player Block -->
        <section class="player-section">
          <VideoPlayer @select-video="onNewProject" />
        </section>

        <!-- Right: Subtitles Block -->
        <section class="subtitles-section">
          <SubtitleList
            :chunks="currentProject.chunks || []"
            :project-id="currentProject.id"
          />
        </section>
      </div>
    </main>

    <!-- Global Progress / Status Bar -->
    <transition name="fade">
      <div v-if="statusMessage || isLoading" class="global-status-bar">
        <Loader2 :size="16" class="spin status-spinner" />
        <span class="status-text">{{ statusMessage || 'Processing...' }}</span>
      </div>
    </transition>

    <!-- Global Error Toast -->
    <transition name="fade">
      <div v-if="errorMessage" class="global-error-toast">
        <AlertTriangle :size="18" class="error-icon" />
        <span class="error-text">{{ errorMessage }}</span>
        <button class="btn btn-icon error-close" @click="errorMessage = null">
          <X :size="16" />
        </button>
      </div>
    </transition>

    <!-- Modals -->
    <ProjectModal
      v-if="showProjectsModal"
      @close="showProjectsModal = false"
      @select-video="onNewProject"
    />

    <ExportModal
      v-if="showExportModal"
      @close="showExportModal = false"
    />

    <SettingsModal
      v-if="showSettingsModal"
      @close="showSettingsModal = false"
    />

    <!-- Hidden fallback file input for browser testing -->
    <input
      ref="fileInputRef"
      type="file"
      accept="video/*"
      style="display: none"
      @change="onFileSelected"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import {
  Sparkles,
  Plus,
  FolderOpen,
  Loader2,
  AlertTriangle,
  X
} from 'lucide-vue-next'
import HeaderBar from './components/HeaderBar.vue'
import VideoPlayer from './components/VideoPlayer.vue'
import SubtitleList from './components/SubtitleList.vue'
import ProjectModal from './components/ProjectModal.vue'
import ExportModal from './components/ExportModal.vue'
import SettingsModal from './components/SettingsModal.vue'
import { useProject } from './composables/useProject'
import { useSettings } from './composables/useSettings'

const {
  currentProject,
  projectList,
  isLoading,
  statusMessage,
  errorMessage,
  refreshProjectList,
  createProject,
  openProject
} = useProject()

const showProjectsModal = ref(false)
const showExportModal = ref(false)
const showSettingsModal = ref(false)
const fileInputRef = ref<HTMLInputElement | null>(null)

const { loadSettings } = useSettings()

onMounted(async () => {
  await loadSettings()
  await refreshProjectList()
  // If there are existing projects and none open, show project modal
  if (projectList.value.length > 0 && !currentProject.value) {
    showProjectsModal.value = true
  }
})

async function onNewProject() {
  if (window.electronAPI?.openVideoDialog) {
    const videoPath = await window.electronAPI.openVideoDialog()
    if (videoPath) {
      showProjectsModal.value = false
      await createProject(videoPath)
    }
  } else {
    // Web fallback
    fileInputRef.value?.click()
  }
}

async function onFileSelected(e: Event) {
  const target = e.target as HTMLInputElement
  const file = target.files?.[0]
  if (file) {
    // If running in browser or file path is accessible
    const filePath = (file as any).path || file.name
    await createProject(filePath)
  }
}
</script>

<style scoped lang="scss">
.app-layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
  width: 100vw;
  background: var(--bg-main);
  overflow: hidden;
}

.main-workspace {
  flex: 1;
  display: flex;
  overflow: hidden;
  position: relative;
}

.project-workspace {
  display: grid;
  grid-template-columns: minmax(420px, 1fr) minmax(500px, 1.2fr);
  width: 100%;
  height: 100%;
  padding: 12px;
  gap: 12px;
  overflow: hidden;

  .player-section {
    height: 100%;
    overflow: hidden;
  }

  .subtitles-section {
    height: 100%;
    overflow: hidden;
  }
}

.welcome-screen {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;

  .welcome-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    max-width: 520px;
    background: var(--bg-surface);
    border: 1px solid var(--border-color);
    padding: 36px 32px;
    border-radius: var(--radius-lg);
    box-shadow: 0 16px 40px rgba(0, 0, 0, 0.4);

    .welcome-icon-box {
      width: 64px;
      height: 64px;
      border-radius: 16px;
      background: linear-gradient(135deg, var(--primary) 0%, var(--accent) 100%);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #fff;
      margin-bottom: 20px;
      box-shadow: 0 4px 20px var(--primary-glow);
    }

    h2 {
      font-size: 22px;
      font-weight: 700;
      margin-bottom: 10px;
    }

    p {
      color: var(--text-muted);
      font-size: 14px;
      line-height: 1.6;
      margin-bottom: 28px;
    }

    .welcome-actions {
      display: flex;
      gap: 12px;
      margin-bottom: 20px;

      .btn-lg {
        padding: 10px 18px;
        font-size: 14px;
      }
    }

    .project-path-note {
      font-size: 12px;
      color: var(--text-dim);

      code {
        color: var(--accent);
        font-family: var(--font-mono);
      }
    }
  }
}

.global-status-bar {
  position: fixed;
  bottom: 20px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 18px;
  background: rgba(20, 21, 24, 0.95);
  border: 1px solid var(--primary);
  border-radius: 24px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.6);
  z-index: 50;

  .status-spinner {
    color: var(--primary);
  }

  .status-text {
    font-size: 13px;
    font-weight: 500;
    color: #e5e7eb;
  }
}

.global-error-toast {
  position: fixed;
  bottom: 20px;
  right: 20px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  background: #7f1d1d;
  border: 1px solid #b91c1c;
  color: #fecaca;
  border-radius: var(--radius-sm);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.5);
  max-width: 450px;
  z-index: 90;

  .error-text {
    font-size: 13px;
    flex: 1;
  }

  .error-close {
    color: #fecaca;
  }
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.fade-enter-from,
.fade-leave-to {
  opacity: 0;
  transform: translate(-50%, 10px);
}
</style>
