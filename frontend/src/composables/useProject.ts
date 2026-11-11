import { ref, computed } from 'vue'
import { api } from '../api/client'
import type { Project, ProjectSummary, SrtEntry } from '../types'

const currentProject = ref<Project | null>(null)
const projectList = ref<ProjectSummary[]>([])
const isLoading = ref<boolean>(false)
const statusMessage = ref<string>('')
const errorMessage = ref<string | null>(null)
const activeChunkIndex = ref<number>(0)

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

  async function saveChunkEntries(chunkIndex: number, entries: SrtEntry[]) {
    if (!currentProject.value) return
    try {
      await api.saveChunkEntries(currentProject.value.id, chunkIndex, entries)
      const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
      if (chunk) {
        chunk.entries = [...entries]
        chunk.entries_count = entries.length
        chunk.has_srt = true
      }
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to save entries'
      throw err
    }
  }

  async function regenerateSubtitle(chunkIndex: number) {
    if (!currentProject.value) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    if (chunk) chunk.isRegeneratingSub = true
    errorMessage.value = null
    statusMessage.value = `Transcribing & translating Chunk ${chunkIndex + 1} with Gemini...`
    try {
      const newEntries = await api.regenerateSubtitle(currentProject.value.id, chunkIndex)
      if (chunk) {
        chunk.entries = newEntries
        chunk.entries_count = newEntries.length
        chunk.has_srt = true
      }
      statusMessage.value = ''
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to regenerate subtitle'
      throw err
    } finally {
      if (chunk) chunk.isRegeneratingSub = false
    }
  }

  async function generateChunkAudio(chunkIndex: number) {
    if (!currentProject.value) return
    const chunk = currentProject.value.chunks.find(c => c.chunk_index === chunkIndex)
    if (chunk) chunk.isGeneratingAudio = true
    errorMessage.value = null
    statusMessage.value = `Generating TTS & overlaying dubbed audio for Subtitle ${chunkIndex + 1}...`
    try {
      const dubbedPath = await api.generateChunkAudio(currentProject.value.id, chunkIndex)
      if (chunk) {
        chunk.has_dubbed_audio = true
        chunk.dubbed_audio_path = dubbedPath
      }
      statusMessage.value = ''
      return dubbedPath
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to generate chunk dubbed audio'
      throw err
    } finally {
      if (chunk) chunk.isGeneratingAudio = false
    }
  }

  async function regenerateEntryAudio(chunkIndex: number, entry: SrtEntry) {
    if (!currentProject.value) return
    entry.loading = true
    try {
      const audioPath = await api.regenerateEntryAudio(
        currentProject.value.id,
        chunkIndex,
        entry.id,
        entry.text,
        entry.voice_profile
      )
      return audioPath
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to regenerate entry audio'
      throw err
    } finally {
      entry.loading = false
    }
  }

  async function exportVideo(outputDir: string, outputFilename?: string) {
    if (!currentProject.value) return
    isLoading.value = true
    statusMessage.value = 'Rendering dubbed chunks and muxing into final video...'
    errorMessage.value = null
    try {
      const exportedFile = await api.exportProject(currentProject.value.id, outputDir, outputFilename)
      statusMessage.value = ''
      return exportedFile
    } catch (err: any) {
      errorMessage.value = err.message || 'Failed to export video'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  return {
    currentProject,
    projectList,
    isLoading,
    statusMessage,
    errorMessage,
    activeChunkIndex,
    refreshProjectList,
    openProject,
    createProject,
    deleteProject,
    saveChunkEntries,
    regenerateSubtitle,
    generateChunkAudio,
    regenerateEntryAudio,
    exportVideo
  }
}
