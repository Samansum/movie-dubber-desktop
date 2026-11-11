import { ref } from 'vue'

const currentTime = ref<number>(0)
const duration = ref<number>(0)
const isPlaying = ref<boolean>(false)
const isMuteOriginal = ref<boolean>(true)
const isMuteDubbed = ref<boolean>(false)
const videoRef = ref<HTMLVideoElement | null>(null)
const dubbedAudioRef = ref<HTMLAudioElement | null>(null)

export function useVideoPlayer() {
  function formatTime(seconds: number): string {
    if (isNaN(seconds) || seconds < 0) return '00:00'
    const h = Math.floor(seconds / 3600)
    const m = Math.floor((seconds % 3600) / 60)
    const s = Math.floor(seconds % 60)
    if (h > 0) {
      return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
    }
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  }

  function togglePlay() {
    if (!videoRef.value) return
    if (videoRef.value.paused) {
      videoRef.value.play()
      if (dubbedAudioRef.value && !isMuteDubbed.value) {
        videoRef.value.muted = isMuteOriginal.value;
        dubbedAudioRef.value.play()
      }
    } else {
      videoRef.value.pause()
      if (dubbedAudioRef.value) {
        dubbedAudioRef.value.pause()
      }
    }
  }

  function seekTo(timeInSeconds: number) {
    if (!videoRef.value) return
    videoRef.value.currentTime = timeInSeconds
    if (dubbedAudioRef.value) {
      dubbedAudioRef.value.currentTime = timeInSeconds
    }
  }

  function toggleMuteOriginal() {
    isMuteOriginal.value = !isMuteOriginal.value
    if (videoRef.value) {
      videoRef.value.muted = isMuteOriginal.value
    }
  }

  function toggleMuteDubbed() {
    isMuteDubbed.value = !isMuteDubbed.value
    if (dubbedAudioRef.value) {
      dubbedAudioRef.value.muted = isMuteDubbed.value
    }
  }

  return {
    currentTime,
    duration,
    isPlaying,
    isMuteOriginal,
    isMuteDubbed,
    videoRef,
    dubbedAudioRef,
    formatTime,
    togglePlay,
    seekTo,
    toggleMuteOriginal,
    toggleMuteDubbed
  }
}
