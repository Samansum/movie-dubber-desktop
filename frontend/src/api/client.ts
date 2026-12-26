import type { Project, ProjectSummary, AppSettings, SrtEntry, BackgroundStatusResponse, TtsEngine } from '../types'

const BASE_URL = 'http://127.0.0.1:8765'

export const api = {
  async checkHealth(): Promise<boolean> {
    try {
      const res = await fetch(`${BASE_URL}/api/health`)
      return res.ok
    } catch {
      return false
    }
  },

  async getSettings(): Promise<AppSettings> {
    const res = await fetch(`${BASE_URL}/api/settings`)
    if (!res.ok) throw new Error('Failed to load settings')
    return res.json()
  },

  async updateSettings(settings: AppSettings): Promise<void> {
    const res = await fetch(`${BASE_URL}/api/settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    })
    if (!res.ok) throw new Error('Failed to update settings')
  },

  async listProjects(): Promise<ProjectSummary[]> {
    const res = await fetch(`${BASE_URL}/api/projects`)
    if (!res.ok) throw new Error('Failed to load project list')
    return res.json()
  },

  async createProject(videoPath: string): Promise<Project> {
    const res = await fetch(`${BASE_URL}/api/projects/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_path: videoPath })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to create project')
    }
    return res.json()
  },

  async getProject(projectId: string): Promise<Project> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}`)
    if (!res.ok) throw new Error('Failed to load project details')
    return res.json()
  },

  async deleteProject(projectId: string): Promise<void> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}`, {
      method: 'DELETE'
    })
    if (!res.ok) throw new Error('Failed to delete project')
  },

  async saveChunkEntries(
    projectId: string,
    chunkIndex: number,
    entries: SrtEntry[],
    preserveOverlap: boolean = false
  ): Promise<{ success: boolean; entries_count: number; entries: SrtEntry[] }> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/save-entries`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chunk_index: chunkIndex, entries, preserve_overlap: preserveOverlap })
    })
    if (!res.ok) throw new Error('Failed to save subtitle entries')
    return await res.json()
  },

  async importChunkSrt(projectId: string, chunkIndex: number, srtContent: string): Promise<{ success: boolean; entries_count: number; entries: SrtEntry[] }> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/import-srt`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chunk_index: chunkIndex, srt_content: srtContent })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to import SRT')
    }
    return await res.json()
  },

  async regenerateSubtitle(projectId: string, chunkIndex: number): Promise<SrtEntry[]> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/regenerate-subtitle`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chunk_index: chunkIndex })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to regenerate subtitle')
    }
    const data = await res.json()
    return data.entries
  },

  async generateChunkAudio(
    projectId: string,
    chunkIndex: number,
    force: boolean = false,
    ttsEngine: TtsEngine = 'edge-tts',
    defaultCharacter?: string
  ): Promise<{ dubbed_audio_path: string; entry_audio_meta?: Record<string, { has_audio: boolean; audio_duration_ms: number | null }> }> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/generate-chunk-audio`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chunk_index: chunkIndex,
        force,
        tts_engine: ttsEngine,
        default_character: defaultCharacter
      })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to generate chunk dubbed audio')
    }
    return await res.json()
  },

  async regenerateEntryAudio(
    projectId: string,
    chunkIndex: number,
    entryId: number,
    text: string,
    voiceProfile: string,
    ttsEngine: TtsEngine = 'edge-tts',
    defaultCharacter?: string,
    voiceEffect?: string
  ): Promise<{ audio_path: string; entry_audio_meta?: Record<string, { has_audio: boolean; audio_duration_ms: number | null }> }> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/regenerate-entry-audio`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chunk_index: chunkIndex,
        entry_id: entryId,
        text,
        voice_profile: voiceProfile,
        tts_engine: ttsEngine,
        default_character: defaultCharacter,
        voice_effect: voiceEffect
      })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to generate entry audio')
    }
    return await res.json()
  },

  async getVoxCpmCharacters(): Promise<string[]> {
    const res = await fetch(`${BASE_URL}/api/voxcpm/characters`)
    if (!res.ok) throw new Error('Failed to load VoxCPM2 character voices')
    const data = await res.json()
    return data.characters || []
  },

  async clearChunkCache(projectId: string, chunkIndex: number): Promise<{ success: boolean; chunk_index: number; deleted_files: number; freed_bytes: number }> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/clear-chunk-cache`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chunk_index: chunkIndex })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to clear SRT group cache')
    }
    return res.json()
  },

  async getBackgroundStatus(projectId: string): Promise<BackgroundStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/background-status`)
    if (!res.ok) throw new Error('Failed to get background audio status')
    return res.json()
  },

  async extractBackground(projectId: string, force: boolean = true): Promise<BackgroundStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/extract-background`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ force })
    })
    if (!res.ok) throw new Error('Failed to extract background sound')
    return res.json()
  },

  async exportProject(
    projectId: string,
    outputDir: string,
    outputFilename?: string,
    includeBackground: boolean = true
  ): Promise<string> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        output_dir: outputDir,
        output_filename: outputFilename,
        include_background: includeBackground
      })
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to export dubbed video')
    }
    const data = await res.json()
    return data.exported_file
  },

  async clearCache(projectId: string): Promise<{ success: boolean; project_id: string; deleted_files: number; freed_bytes: number }> {
    const res = await fetch(`${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/clear-cache`, {
      method: 'POST'
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || 'Failed to clear cache')
    }
    return res.json()
  },

  getEntryPreviewAudioUrl(
    projectId: string,
    chunkIndex: number,
    entryId: number,
    voiceEffect?: string,
    cacheBust?: string | number
  ): string {
    const params = new URLSearchParams({
      chunk_index: String(chunkIndex),
      entry_id: String(entryId),
      voice_effect: voiceEffect || 'none'
    })
    if (cacheBust !== undefined) {
      params.set('t', String(cacheBust))
    }
    return `${BASE_URL}/api/projects/${encodeURIComponent(projectId)}/preview-entry-audio?${params.toString()}`
  },

  getMediaStreamUrl(filePath: string, cacheBust?: string | number): string {
    if (!filePath) return ''
    const bustSuffix = cacheBust !== undefined ? `${cacheBust}` : ''
    // In Electron, stream directly from disk via native media protocol for zero backend latency and no freezing
    if (typeof window !== 'undefined' && (window as any).electronAPI?.isElectron) {
      const normalized = filePath.replace(/\\/g, '/')
      const base = `media://local/${encodeURI(normalized)}`
      return bustSuffix ? `${base}?t=${encodeURIComponent(bustSuffix)}` : base
    }
    const base = `${BASE_URL}/api/media/stream?path=${encodeURIComponent(filePath)}`
    return bustSuffix ? `${base}&t=${encodeURIComponent(bustSuffix)}` : base
  }
}
