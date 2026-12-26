import { ref, computed } from 'vue'
import { api } from '../api/client'
import type { Project, ProjectSummary, SrtEntry, TtsEngine } from '../types'

const currentProject = ref<Project | null>(null)
const projectList = ref<ProjectSummary[]>([])
const voxcpmCharacters = ref<string[]>([])
const isLoading = ref<boolean>(false)
const isClearingCache = ref<boolean>(false)
const isRefreshingSrts = ref<boolean>(false)
const statusMessage = ref<string>('')
const errorMessage = ref<string | null>(null)
const activeChunkIndex = ref<number>(0)

const isAudioProcessing = computed<boolean>(() => {
  if (isClearingCache.value) return true
  if (isLoading.value) return true
  const proj = currentProject.value
  if (!proj) return false
  if (proj.is_extracting_background) return true
  if (proj.chunks?.some(c => c.isGeneratingAudio || c.entries?.some(e => e.loading))) {
    return true
  }
  return false
})

let bgPollTimer: any = null

function startBackgroundPoll(projectId: string) {
  if (bgPollTimer) clearInterval(bgPollTimer)
  bgPollTimer = setInterval(async () => {
    if (!currentProject.value || currentProject.value.id !== projectId) {
      clearInterval(bgPollTimer)
      bgPollTimer = null
      return
    }
    try {
      const status = await api.getBackgroundStatus(projectId)
      if (currentProject.value && currentProject.value.id === projectId) {
        currentProject.value.has_background_audio = status.has_background_audio
        currentProject.value.background_audio_path = status.background_audio_path
        currentProject.value.has_audio_without_background = status.has_audio_without_background
        currentProject.value.audio_without_background_path = status.audio_without_background_path
        currentProject.value.is_extracting_background = status.is_extracting_background
        currentProject.value.background_extraction_error = status.error
        currentProject.value.background_device = status.device
        currentProject.value.background_device_name = status.device_name
        currentProject.value.background_vram_gb = status.vram_gb
        currentProject.value.background_progress = status.progress
        currentProject.value.background_progress_percent = status.progress_percent
        currentProject.value.background_message = status.message
      }
      if (!status.is_extracting_background) {
        clearInterval(bgPollTimer)
        bgPollTimer = null
        api.getProject(projectId).then(updated => {
          if (currentProject.value && currentProject.value.id === projectId) {
            currentProject.value = updated
          }
        }).catch(() => {})
      }
    } catch {
      clearInterval(bgPollTimer)
      bgPollTimer = null
    }
  }, 2500)
}

export function useProject() {
  async function refreshProjectList() {
    try {
      projectList.value = await api.listProjects()
    } catch (err: any) {
      console.error('Failed to list projects:', err)
    }
  }

  async function openProject(projectId: string) {
    isLoading.value = true
    statusMessage.value = 'Loading project...'
    errorMessage.value = null
    try {
      const proj = await api.getProject(projectId)
      currentProject.value = proj
      activeChunkIndex.value = 0
      statusMessage.value = ''
      if (proj.is_extracting_background) {
        startBackgroundPoll(proj.id)
      }
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to open project'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function createProject(videoPath: string) {
    isLoading.value = true
    statusMessage.value = 'Extracting audio & splitting into silence-aligned chunks...'
    errorMessage.value = null
    try {
      const proj = await api.createProject(videoPath)
      currentProject.value = proj
      activeChunkIndex.value = 0
      await refreshProjectList()
      statusMessage.value = ''
      if (proj.is_extracting_background) {
        startBackgroundPoll(proj.id)
      }
      return proj
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to create project'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function deleteProject(projectId: string) {
    try {
      await api.deleteProject(projectId)
      if (currentProject.value?.id === projectId) {
        currentProject.value = null
      }
      await refreshProjectList()
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to delete project'
      throw err
    }
  }

  async function saveChunkEntries(chunkIndex: number, entries: SrtEntry[], preserveOverlap: boolean = false) {
    if (!currentProject.value) return
    try {
      const res = await api.saveChunkEntries(currentProject.value.id, chunkIndex, entries, preserveOverlap)
      const updatedEntries = res?.entries || entries
      const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
      if (chunk) {
        chunk.entries = [...updatedEntries]
        chunk.entries_count = updatedEntries.length
        chunk.has_srt = true
      }
      return updatedEntries
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to save entries'
      throw err
    }
  }

  async function importChunkSrt(chunkIndex: number, srtContent: string) {
    if (!currentProject.value) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    if (chunk) chunk.isRegeneratingSub = true
    errorMessage.value = null
    try {
      const res = await api.importChunkSrt(currentProject.value.id, chunkIndex, srtContent)
      const updatedEntries = res?.entries || []
      if (chunk) {
        chunk.entries = [...updatedEntries]
        chunk.entries_count = updatedEntries.length
        chunk.has_srt = true
      }
      return updatedEntries
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to import SRT'
      throw err
    } finally {
      if (chunk) chunk.isRegeneratingSub = false
    }
  }

  async function regenerateSubtitle(chunkIndex: number) {
    if (!currentProject.value) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    if (chunk) chunk.isRegeneratingSub = true
    errorMessage.value = null
    try {
      const newEntries = await api.regenerateSubtitle(currentProject.value.id, chunkIndex)
      if (chunk) {
        chunk.entries = newEntries
        chunk.entries_count = newEntries.length
        chunk.has_srt = true
      }
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to regenerate subtitle'
      throw err
    } finally {
      if (chunk) chunk.isRegeneratingSub = false
    }
  }

  async function loadVoxCpmCharacters(force: boolean = false): Promise<string[]> {
    if (voxcpmCharacters.value.length > 0 && !force) {
      return voxcpmCharacters.value
    }
    try {
      const chars = await api.getVoxCpmCharacters()
      voxcpmCharacters.value = chars
      return chars
    } catch (err) {
      console.error('Failed to load VoxCPM2 characters:', err)
      return voxcpmCharacters.value
    }
  }

  function applyEntryAudioMeta(
    chunkIndex: number,
    entryAudioMeta?: Record<string, { has_audio: boolean; audio_duration_ms: number | null }>
  ) {
    if (!currentProject.value || !entryAudioMeta) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    if (!chunk?.entries) return
    chunk.entries.forEach((e, idx) => {
      const eid = String(e.id ?? idx + 1)
      const meta = entryAudioMeta[eid]
      if (meta) {
        e.has_audio = meta.has_audio
        e.audio_duration_ms = meta.audio_duration_ms
      }
    })
  }

  async function generateChunkAudio(
    chunkIndex: number,
    force: boolean = false,
    ttsEngine: TtsEngine = 'edge-tts',
    defaultCharacter?: string
  ) {
    if (!currentProject.value) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    if (chunk) chunk.isGeneratingAudio = true
    errorMessage.value = null
    try {
      const res = await api.generateChunkAudio(
        currentProject.value.id,
        chunkIndex,
        force,
        ttsEngine,
        defaultCharacter
      )
      if (chunk) {
        chunk.has_dubbed_audio = true
        chunk.dubbed_audio_path = res.dubbed_audio_path
        chunk.dubbed_audio_version = Date.now()
      }
      applyEntryAudioMeta(chunkIndex, res.entry_audio_meta)
      return res.dubbed_audio_path
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to generate chunk dubbed audio'
      throw err
    } finally {
      if (chunk) chunk.isGeneratingAudio = false
    }
  }

  async function regenerateEntryAudio(
    chunkIndex: number,
    entry: SrtEntry,
    ttsEngine: TtsEngine = 'edge-tts',
    defaultCharacter?: string
  ) {
    if (!currentProject.value) return
    entry.loading = true
    try {
      const res = await api.regenerateEntryAudio(
        currentProject.value.id,
        chunkIndex,
        entry.id,
        entry.text,
        entry.voice_profile,
        ttsEngine,
        defaultCharacter,
        entry.voice_effect
      )
      applyEntryAudioMeta(chunkIndex, res.entry_audio_meta)
      return res.audio_path
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to regenerate entry audio'
      throw err
    } finally {
      entry.loading = false
    }
  }

  async function clearChunkCache(chunkIndex: number) {
    if (!currentProject.value) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    errorMessage.value = null
    try {
      const res = await api.clearChunkCache(currentProject.value.id, chunkIndex)
      if (chunk) {
        chunk.has_dubbed_audio = false
        chunk.dubbed_audio_path = ''
        chunk.dubbed_audio_version = Date.now()
        chunk.entries?.forEach(e => {
          e.has_audio = false
          e.audio_duration_ms = null
        })
      }
      return res
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to clear SRT group cache'
      throw err
    }
  }

  async function exportVideo(outputDir: string, outputFilename?: string, includeBackground: boolean = true) {
    if (!currentProject.value) return
    isLoading.value = true
    statusMessage.value = 'Rendering dubbed chunks and muxing into final video...'
    errorMessage.value = null
    try {
      const exportedFile = await api.exportProject(
        currentProject.value.id,
        outputDir,
        outputFilename,
        includeBackground
      )
      statusMessage.value = ''
      return exportedFile
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to export video'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function retryBackgroundExtraction() {
    if (!currentProject.value) return
    const pid = currentProject.value.id
    currentProject.value.is_extracting_background = true
    currentProject.value.background_extraction_error = null
    try {
      const res = await api.extractBackground(pid, true)
      if (currentProject.value && currentProject.value.id === pid) {
        currentProject.value.has_background_audio = res.has_background_audio
        currentProject.value.background_audio_path = res.background_audio_path
        currentProject.value.is_extracting_background = res.is_extracting_background
        currentProject.value.background_extraction_error = res.error
        currentProject.value.background_device = res.device
        currentProject.value.background_device_name = res.device_name
        currentProject.value.background_vram_gb = res.vram_gb
        currentProject.value.background_progress = res.progress
        currentProject.value.background_progress_percent = res.progress_percent
        currentProject.value.background_message = res.message
      }
      if (res.is_extracting_background) {
        startBackgroundPoll(pid)
      }
    } catch (err: any) {
      if (currentProject.value && currentProject.value.id === pid) {
        currentProject.value.is_extracting_background = false
        currentProject.value.background_extraction_error = err.message || 'Background extraction failed'
      }
    }
  }

  async function clearCache() {
    if (!currentProject.value) return
    if (isAudioProcessing.value && !isClearingCache.value) {
      throw new Error('Cannot clear cache while audio processing is in progress')
    }
    isClearingCache.value = true
    errorMessage.value = null
    try {
      const res = await api.clearCache(currentProject.value.id)
      return res
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to clear cache'
      throw err
    } finally {
      isClearingCache.value = false
    }
  }

  async function refreshSrts() {
    if (!currentProject.value || isRefreshingSrts.value) return
    const pid = currentProject.value.id
    isRefreshingSrts.value = true
    errorMessage.value = null
    try {
      const updated = await api.getProject(pid)
      if (currentProject.value && currentProject.value.id === pid) {
        const existingByIndex = new Map(
          currentProject.value.chunks.map(c => [c.chunk_index, c])
        )
        updated.chunks = updated.chunks.map(newChunk => {
          const prev = existingByIndex.get(newChunk.chunk_index)
          if (!prev) return newChunk
          return {
            ...newChunk,
            isGeneratingAudio: prev.isGeneratingAudio,
            isRegeneratingSub: prev.isRegeneratingSub,
            dubbed_audio_version: prev.dubbed_audio_version
          }
        })
        currentProject.value = updated
      }
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to refresh SRT files'
      throw err
    } finally {
      isRefreshingSrts.value = false
    }
  }

  return {
    currentProject,
    projectList,
    voxcpmCharacters,
    isLoading,
    isClearingCache,
    isRefreshingSrts,
    isAudioProcessing,
    statusMessage,
    errorMessage,
    activeChunkIndex,
    refreshProjectList,
    openProject,
    createProject,
    deleteProject,
    saveChunkEntries,
    importChunkSrt,
    regenerateSubtitle,
    loadVoxCpmCharacters,
    generateChunkAudio,
    regenerateEntryAudio,
    clearChunkCache,
    clearCache,
    refreshSrts,
    exportVideo,
    retryBackgroundExtraction
  }
}
