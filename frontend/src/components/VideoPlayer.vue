<template>
  <div class="video-player-container">
    <div class="video-wrapper">
      <video
        ref="videoRef"
        class="main-video"
        :src="videoStreamUrl"
        @timeupdate="onTimeUpdate"
        @loadedmetadata="onLoadedMetadata"
        @play="onVideoPlay"
        @pause="onVideoPause"
        @seeked="onVideoSeeked"
        @click="togglePlay"
      ></video>

      <!-- Overlay Play Button when paused -->
      <div v-if="!isPlaying && videoStreamUrl" class="play-overlay" @click="togglePlay">
        <div class="play-circle">
          <Play :size="32" />
        </div>
      </div>

      <!-- No Video Placeholder -->
      <div v-if="!videoStreamUrl" class="empty-placeholder">
        <VideoOff :size="48" class="empty-icon" />
        <p>No video loaded</p>
        <button class="btn btn-primary" @click="$emit('select-video')">
          <Plus :size="16" />
          Load Video
        </button>
      </div>

      <!-- Dubbed Audio Sync Element -->
      <audio
        ref="dubbedAudioRef"
        :src="dubbedAudioUrl"
        preload="auto"
        @canplay="onAudioCanPlay"
        @loadedmetadata="onAudioLoadedMetadata"
      ></audio>

      <!-- Background Audio Sync Element -->
      <audio
        ref="backgroundAudioRef"
        :src="backgroundAudioUrl"
        preload="auto"
        @canplay="onBackgroundAudioCanPlay"
        @loadedmetadata="onBackgroundAudioLoadedMetadata"
      ></audio>
    </div>

    <!-- Controls Bar -->
    <div class="controls-bar" v-if="videoStreamUrl">
      <!-- Progress Scrubber -->
      <div class="timeline-container" @click="onTimelineClick">
        <div class="timeline-track">
          <!-- Chunk Markers on Timeline -->
          <div
            v-for="chunk in currentProject?.chunks || []"
            :key="chunk.chunk_index"
            class="chunk-marker"
            :style="{
              left: `${(chunk.start_time / duration) * 100}%`,
              width: `${(chunk.duration / duration) * 100}%`
            }"
            :class="{
              active: currentTime >= chunk.start_time && currentTime < chunk.end_time,
              dubbed: chunk.has_dubbed_audio
            }"
            :title="`SRT ${chunk.subtitle_num} (${formatTime(chunk.start_time)} - ${formatTime(chunk.end_time)})`"
          ></div>
          <!-- Current Played Bar -->
          <div
            class="timeline-progress"
            :style="{ width: `${progressPercent}%` }"
          ></div>
        </div>
      </div>

      <!-- Control Buttons -->
      <div class="controls-row">
        <div class="left-controls">
          <button class="btn btn-icon" @click="togglePlay" :title="isPlaying ? 'Pause (Space)' : 'Play (Space)'">
            <Pause v-if="isPlaying" :size="20" />
            <Play v-else :size="20" />
          </button>

          <button class="btn btn-icon" @click="seekRelative(-5)" title="Rewind 5s">
            <RotateCcw :size="16" />
          </button>
          <button class="btn btn-icon" @click="seekRelative(5)" title="Forward 5s">
            <RotateCw :size="16" />
          </button>

          <div class="time-display">
            <span class="current">{{ formatTime(currentTime) }}</span>
            <span class="divider">/</span>
            <span class="total">{{ formatTime(duration) }}</span>
          </div>
        </div>

        <!-- Audio Toggles (Original vs Background vs Dubbed) -->
        <div class="right-controls">
          <!-- Original Audio Toggle -->
          <div class="audio-toggle" :class="{ muted: isMuteOriginal }" @click="toggleMuteOriginal" title="Toggle Original Video Audio">
            <VolumeX v-if="isMuteOriginal" :size="16" />
            <Volume2 v-else :size="16" />
            <span>Original</span>
            <span class="state-pill">{{ isMuteOriginal ? 'Muted' : 'Active' }}</span>
          </div>

          <!-- Background Audio Toggle -->
          <div
            class="audio-toggle background"
            :class="{
              muted: isMuteBackground || !hasBackgroundAudio,
              disabled: !hasBackgroundAudio && !isExtractingBackground && !hasBackgroundError,
              error: hasBackgroundError
            }"
            @click="handleBackgroundClick"
            :title="backgroundTooltip"
          >
            <Loader2 v-if="isExtractingBackground" :size="16" class="spin" />
            <AlertCircle v-else-if="hasBackgroundError" :size="16" class="text-danger" />
            <VolumeX v-else-if="isMuteBackground || !hasBackgroundAudio" :size="16" />
            <Volume2 v-else :size="16" />
            <span>Background</span>
            <span class="state-pill" :class="{ 'pill-error': hasBackgroundError }">
              {{ backgroundPillText }}
            </span>
          </div>

          <!-- Dubbed Audio Toggle -->
          <div
            class="audio-toggle dubbed"
            :class="{
              muted: isMuteDubbed || !hasCurrentChunkDubbed,
              disabled: !hasCurrentChunkDubbed
            }"
            @click="toggleMuteDubbed"
          >
            <VolumeX v-if="isMuteDubbed || !hasCurrentChunkDubbed" :size="16" />
            <Volume2 v-else :size="16" />
            <span>Dubbed</span>
            <span class="state-pill">
              {{ !hasCurrentChunkDubbed ? 'No Audio' : isMuteDubbed ? 'Muted' : 'Active' }}
            </span>
          </div>

          <!-- Speed Control -->
          <div class="speed-control" @click.stop>
            <button
              class="speed-btn"
              :class="{ active: playbackRate !== 1 }"
              @click="showSpeedMenu = !showSpeedMenu"
              title="Playback Speed"
            >
              {{ playbackRate }}x
            </button>
            <div v-if="showSpeedMenu" class="speed-menu">
              <button
                v-for="rate in speedOptions"
                :key="rate"
                class="speed-option"
                :class="{ selected: playbackRate === rate }"
                @click="selectSpeed(rate)"
              >
                {{ rate }}x
              </button>
            </div>
          </div>

          <!-- Fullscreen -->
          <button class="btn btn-icon" @click="toggleFullscreen" title="Fullscreen">
            <Maximize :size="16" />
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import {
  Play,
  Pause,
  RotateCcw,
  RotateCw,
  Volume2,
  VolumeX,
  Maximize,
  VideoOff,
  Plus,
  Loader2,
  AlertCircle
} from 'lucide-vue-next'
import { useProject } from '../composables/useProject'
import { useVideoPlayer } from '../composables/useVideoPlayer'
import { api } from '../api/client'

defineEmits(['select-video'])

const { currentProject, retryBackgroundExtraction } = useProject()
const {
  currentTime,
  duration,
  isPlaying,
  isMuteOriginal,
  isMuteDubbed,
  isMuteBackground,
  playbackRate,
  videoRef,
  dubbedAudioRef,
  backgroundAudioRef,
  formatTime,
  togglePlay,
  seekTo,
  toggleMuteOriginal,
  toggleMuteDubbed,
  toggleMuteBackground,
  setPlaybackRate
} = useVideoPlayer()

const speedOptions = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2]
const showSpeedMenu = ref(false)

function selectSpeed(rate: number) {
  setPlaybackRate(rate)
  showSpeedMenu.value = false
}

function closeSpeedMenu() {
  showSpeedMenu.value = false
}

const videoStreamUrl = computed(() => {
  if (!currentProject.value?.original_video_path) return ''
  return api.getMediaStreamUrl(currentProject.value.original_video_path)
})

// Current chunk determination
const currentChunk = computed(() => {
  if (!currentProject.value?.chunks) return null
  return currentProject.value.chunks.find(
    c => currentTime.value >= c.start_time && currentTime.value < c.end_time
  )
})

const hasCurrentChunkDubbed = computed(() => {
  return !!currentChunk.value?.has_dubbed_audio
})

const dubbedAudioUrl = computed(() => {
  if (!currentChunk.value?.dubbed_audio_path || !currentChunk.value?.has_dubbed_audio) return ''
  return api.getMediaStreamUrl(
    currentChunk.value.dubbed_audio_path,
    currentChunk.value.dubbed_audio_version
  )
})

const backgroundAudioUrl = computed(() => {
  if (!currentProject.value?.background_audio_path || !currentProject.value?.has_background_audio) return ''
  return api.getMediaStreamUrl(currentProject.value.background_audio_path)
})

const hasBackgroundAudio = computed(() => {
  return !!currentProject.value?.has_background_audio
})

const isExtractingBackground = computed(() => {
  return !!currentProject.value?.is_extracting_background
})

const hasBackgroundError = computed(() => {
  return !hasBackgroundAudio.value && !isExtractingBackground.value && !!currentProject.value?.background_extraction_error
})

const backgroundTooltip = computed(() => {
  const devName = currentProject.value?.background_device_name || (currentProject.value?.background_device === 'cuda' ? 'GPU' : 'CPU')
  if (isExtractingBackground.value) {
    const prog = currentProject.value?.background_progress ? ` (${currentProject.value.background_progress})` : ''
    return `Extracting background sound with Demucs${prog} on ${devName}...`
  }
  if (hasBackgroundError.value) return `Extraction failed: ${currentProject.value?.background_extraction_error}. Click to retry.`
  if (!hasBackgroundAudio.value) return 'No background audio available'
  return `${isMuteBackground.value ? 'Unmute' : 'Mute'} background sound (${devName})`
})

const backgroundPillText = computed(() => {
  if (isExtractingBackground.value) {
    if (currentProject.value?.background_progress) {
      return `Extracting ${currentProject.value.background_progress}`
    }
    return 'Extracting...'
  }
  if (hasBackgroundError.value) return 'Retry'
  if (!hasBackgroundAudio.value) return 'No Audio'
  return isMuteBackground.value ? 'Muted' : 'Active'
})

function handleBackgroundClick() {
  if (isExtractingBackground.value) return
  if (hasBackgroundError.value || (!hasBackgroundAudio.value && currentProject.value)) {
    retryBackgroundExtraction()
    return
  }
  toggleMuteBackground()
}

const progressPercent = computed(() => {
  if (duration.value <= 0) return 0
  return Math.min(100, Math.max(0, (currentTime.value / duration.value) * 100))
})

function syncAndPlayDubbedAudio() {
  if (!dubbedAudioRef.value || !currentChunk.value || !hasCurrentChunkDubbed.value) {
    if (dubbedAudioRef.value && !dubbedAudioRef.value.paused) {
      dubbedAudioRef.value.pause()
    }
    return
  }
  if (isMuteDubbed.value) {
    if (!dubbedAudioRef.value.paused) {
      dubbedAudioRef.value.pause()
    }
    return
  }

  const chunkOffset = Math.max(0, (videoRef.value?.currentTime ?? currentTime.value) - currentChunk.value.start_time)

  if (dubbedAudioRef.value.playbackRate !== playbackRate.value) {
    dubbedAudioRef.value.playbackRate = playbackRate.value
  }

  if (dubbedAudioRef.value.readyState >= 1) {
    if (Math.abs(dubbedAudioRef.value.currentTime - chunkOffset) > 0.15) {
      dubbedAudioRef.value.currentTime = chunkOffset
    }
  }

  if (videoRef.value && !videoRef.value.paused) {
    dubbedAudioRef.value.play().catch(() => {})
  } else {
    dubbedAudioRef.value.pause()
  }
}

function syncAndPlayBackgroundAudio() {
  if (!backgroundAudioRef.value || !hasBackgroundAudio.value) {
    if (backgroundAudioRef.value && !backgroundAudioRef.value.paused) {
      backgroundAudioRef.value.pause()
    }
    return
  }
  if (isMuteBackground.value) {
    if (!backgroundAudioRef.value.paused) {
      backgroundAudioRef.value.pause()
    }
    return
  }

  const currentVidTime = videoRef.value?.currentTime ?? currentTime.value

  if (backgroundAudioRef.value.playbackRate !== playbackRate.value) {
    backgroundAudioRef.value.playbackRate = playbackRate.value
  }

  if (backgroundAudioRef.value.readyState >= 1) {
    if (Math.abs(backgroundAudioRef.value.currentTime - currentVidTime) > 0.15) {
      backgroundAudioRef.value.currentTime = currentVidTime
    }
  }

  if (videoRef.value && !videoRef.value.paused) {
    backgroundAudioRef.value.play().catch(() => {})
  } else {
    backgroundAudioRef.value.pause()
  }
}

function onAudioCanPlay() {
  syncAndPlayDubbedAudio()
}

function onAudioLoadedMetadata() {
  syncAndPlayDubbedAudio()
}

function onBackgroundAudioCanPlay() {
  syncAndPlayBackgroundAudio()
}

function onBackgroundAudioLoadedMetadata() {
  syncAndPlayBackgroundAudio()
}

function onVideoPlay() {
  isPlaying.value = true
  if (videoRef.value) {
    videoRef.value.muted = isMuteOriginal.value
  }
  syncAndPlayDubbedAudio()
  syncAndPlayBackgroundAudio()
}

function onVideoPause() {
  isPlaying.value = false
  if (dubbedAudioRef.value) {
    dubbedAudioRef.value.pause()
  }
  if (backgroundAudioRef.value) {
    backgroundAudioRef.value.pause()
  }
}

function onVideoSeeked() {
  if (videoRef.value) {
    currentTime.value = videoRef.value.currentTime
  }
  syncAndPlayDubbedAudio()
  syncAndPlayBackgroundAudio()
}

function onTimeUpdate() {
  if (videoRef.value) {
    currentTime.value = videoRef.value.currentTime
    
    // Sync dubbed audio playback position if active
    if (dubbedAudioRef.value && currentChunk.value && hasCurrentChunkDubbed.value && !isMuteDubbed.value) {
      const chunkOffset = Math.max(0, currentTime.value - currentChunk.value.start_time)
      if (dubbedAudioRef.value.readyState >= 1 && Math.abs(dubbedAudioRef.value.currentTime - chunkOffset) > 0.25) {
        dubbedAudioRef.value.currentTime = chunkOffset
      }

      // If video is playing but audio got paused (e.g. after src change), resume audio
      if (!videoRef.value.paused && dubbedAudioRef.value.paused && dubbedAudioRef.value.readyState >= 2) {
        dubbedAudioRef.value.play().catch(() => {})
      }
    }

    // Sync background audio playback position if active
    if (backgroundAudioRef.value && hasBackgroundAudio.value && !isMuteBackground.value) {
      if (backgroundAudioRef.value.readyState >= 1 && Math.abs(backgroundAudioRef.value.currentTime - currentTime.value) > 0.25) {
        backgroundAudioRef.value.currentTime = currentTime.value
      }

      if (!videoRef.value.paused && backgroundAudioRef.value.paused && backgroundAudioRef.value.readyState >= 2) {
        backgroundAudioRef.value.play().catch(() => {})
      }
    }
  }
}

function onLoadedMetadata() {
  if (videoRef.value) {
    duration.value = videoRef.value.duration || currentProject.value?.video_duration || 0
    videoRef.value.muted = isMuteOriginal.value
    videoRef.value.playbackRate = playbackRate.value
  }
}

function seekRelative(offset: number) {
  if (!videoRef.value) return
  seekTo(Math.max(0, Math.min(duration.value, currentTime.value + offset)))
}

function onTimelineClick(e: MouseEvent) {
  const target = e.currentTarget as HTMLElement
  const rect = target.getBoundingClientRect()
  const clickX = e.clientX - rect.left
  const ratio = Math.max(0, Math.min(1, clickX / rect.width))
  seekTo(ratio * duration.value)
}

function toggleFullscreen() {
  if (!videoRef.value) return
  if (document.fullscreenElement) {
    document.exitFullscreen()
  } else {
    videoRef.value.requestFullscreen()
  }
}

// Watch dubbed audio URL for chunk changes
watch(dubbedAudioUrl, async (newUrl) => {
  if (!newUrl) {
    if (dubbedAudioRef.value) {
      dubbedAudioRef.value.pause()
    }
    return
  }

  await nextTick()
  if (dubbedAudioRef.value) {
    dubbedAudioRef.value.load()
    syncAndPlayDubbedAudio()
  }
})

// Watch dubbed audio mute state
watch(isMuteDubbed, (muted) => {
  if (dubbedAudioRef.value) {
    dubbedAudioRef.value.muted = muted
    if (muted) {
      dubbedAudioRef.value.pause()
    } else if (videoRef.value && !videoRef.value.paused && hasCurrentChunkDubbed.value) {
      syncAndPlayDubbedAudio()
    }
  }
})

// Watch background audio URL changes
watch(backgroundAudioUrl, async (newUrl) => {
  if (!newUrl) {
    if (backgroundAudioRef.value) {
      backgroundAudioRef.value.pause()
    }
    return
  }

  await nextTick()
  if (backgroundAudioRef.value) {
    backgroundAudioRef.value.load()
    syncAndPlayBackgroundAudio()
  }
})

// Watch background audio mute state
watch(isMuteBackground, (muted) => {
  if (backgroundAudioRef.value) {
    backgroundAudioRef.value.muted = muted
    if (muted) {
      backgroundAudioRef.value.pause()
    } else if (videoRef.value && !videoRef.value.paused && hasBackgroundAudio.value) {
      syncAndPlayBackgroundAudio()
    }
  }
})

// Watch original audio mute state
watch(isMuteOriginal, (muted) => {
  if (videoRef.value) {
    videoRef.value.muted = muted
  }
})

// Spacebar play/pause listener
function onKeyDown(e: KeyboardEvent) {
  if (e.code === 'Space' && (e.target as HTMLElement).tagName !== 'INPUT' && (e.target as HTMLElement).tagName !== 'TEXTAREA') {
    e.preventDefault()
    togglePlay()
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('click', closeSpeedMenu)
  if (videoRef.value) {
    videoRef.value.muted = isMuteOriginal.value
    videoRef.value.playbackRate = playbackRate.value
  }
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('click', closeSpeedMenu)
})
</script>

<style scoped lang="scss">
.video-player-container {
  display: flex;
  flex-direction: column;
  background: #000;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-color);
  overflow: hidden;
  height: 100%;
}

.video-wrapper {
  position: relative;
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #000;
  min-height: 240px;
  overflow: hidden;

  .main-video {
    width: 100%;
    height: 100%;
    object-fit: contain;
    background: #000;
  }
}

.play-overlay {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.3);
  cursor: pointer;
  transition: background 0.2s;

  &:hover {
    background: rgba(0, 0, 0, 0.4);
    .play-circle {
      transform: scale(1.1);
      background: var(--primary);
    }
  }

  .play-circle {
    width: 64px;
    height: 64px;
    border-radius: 50%;
    background: rgba(59, 130, 246, 0.85);
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.5);
    transition: all 0.2s cubic-bezier(0.34, 1.56, 0.64, 1);
  }
}

.empty-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  color: var(--text-dim);

  .empty-icon {
    opacity: 0.4;
  }
}

.controls-bar {
  background: rgba(20, 21, 24, 0.95);
  border-top: 1px solid var(--border-color);
  padding: 8px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.timeline-container {
  width: 100%;
  height: 16px;
  display: flex;
  align-items: center;
  cursor: pointer;

  .timeline-track {
    position: relative;
    width: 100%;
    height: 5px;
    background: #2b2d33;
    border-radius: 3px;
    overflow: hidden;
    transition: height 0.15s;

    &:hover {
      height: 8px;
    }
  }

  .timeline-progress {
    position: absolute;
    top: 0;
    left: 0;
    height: 100%;
    background: linear-gradient(90deg, var(--primary) 0%, var(--accent) 100%);
    border-radius: 3px;
    z-index: 2;
  }

  .chunk-marker {
    position: absolute;
    top: 0;
    height: 100%;
    border-right: 1px solid rgba(255, 255, 255, 0.2);
    background: rgba(255, 255, 255, 0.05);
    z-index: 1;

    &.dubbed {
      background: rgba(16, 185, 129, 0.15);
      border-right-color: rgba(16, 185, 129, 0.4);
    }

    &.active {
      box-shadow: inset 0 -2px 0 var(--accent);
    }
  }
}

.controls-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.left-controls {
  display: flex;
  align-items: center;
  gap: 8px;

  .time-display {
    font-family: var(--font-mono);
    font-size: 12px;
    margin-left: 6px;
    color: var(--text-dim);

    .current {
      color: var(--text-main);
      font-weight: 500;
    }

    .divider {
      margin: 0 4px;
    }
  }
}

.right-controls {
  display: flex;
  align-items: center;
  gap: 10px;

  .audio-toggle {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    background: rgba(28, 29, 33, 0.8);
    border: 1px solid var(--border-color);
    border-radius: var(--radius-sm);
    font-size: 12px;
    cursor: pointer;
    transition: all 0.15s;

    .state-pill {
      font-size: 10px;
      padding: 1px 5px;
      border-radius: 4px;
      background: rgba(16, 185, 129, 0.2);
      color: #6ee7b7;
    }

    &.muted {
      opacity: 0.6;
      border-color: rgba(239, 68, 68, 0.3);
      .state-pill {
        background: rgba(239, 68, 68, 0.2);
        color: #fca5a5;
      }
    }

    &.background {
      border-color: rgba(14, 165, 233, 0.4);
      .state-pill {
        background: rgba(14, 165, 233, 0.2);
        color: #7dd3fc;
      }
      &.muted {
        border-color: var(--border-color);
        .state-pill {
          background: rgba(239, 68, 68, 0.2);
          color: #fca5a5;
        }
      }
      &.error {
        border-color: rgba(239, 68, 68, 0.5);
        cursor: pointer;
        opacity: 0.9;
        .state-pill.pill-error {
          background: rgba(239, 68, 68, 0.25);
          color: #f87171;
          font-weight: 600;
        }
      }
    }

    &.dubbed {
      border-color: rgba(59, 130, 246, 0.4);
      .state-pill {
        background: rgba(59, 130, 246, 0.2);
        color: #bfdbfe;
      }
      &.muted {
        border-color: var(--border-color);
      }
    }

    &.disabled {
      cursor: not-allowed;
      opacity: 0.4;
    }

    &:hover:not(.disabled) {
      border-color: var(--accent);
    }
  }

  .speed-control {
    position: relative;

    .speed-btn {
      display: flex;
      align-items: center;
      justify-content: center;
      min-width: 44px;
      height: 28px;
      padding: 0 8px;
      background: rgba(28, 29, 33, 0.8);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      color: var(--text-main);
      font-family: var(--font-mono);
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s;

      &:hover {
        border-color: var(--accent);
      }

      &.active {
        border-color: var(--primary);
        color: #93c5fd;
        background: rgba(59, 130, 246, 0.15);
      }
    }

    .speed-menu {
      position: absolute;
      bottom: calc(100% + 8px);
      right: 0;
      display: flex;
      flex-direction: column;
      min-width: 72px;
      padding: 4px;
      background: rgba(24, 25, 29, 0.98);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5);
      z-index: 20;

      .speed-option {
        padding: 5px 10px;
        background: transparent;
        border: none;
        border-radius: 4px;
        color: var(--text-dim);
        font-family: var(--font-mono);
        font-size: 12px;
        text-align: center;
        cursor: pointer;
        transition: all 0.12s;

        &:hover {
          background: rgba(255, 255, 255, 0.08);
          color: var(--text-main);
        }

        &.selected {
          background: rgba(59, 130, 246, 0.2);
          color: #93c5fd;
          font-weight: 600;
        }
      }
    }
  }
}
</style>
