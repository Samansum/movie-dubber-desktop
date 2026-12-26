export type TtsEngine = 'edge-tts' | 'voxcpm2'

export interface SrtEntry {
  id: number
  start: string
  end: string
  start_ms: number
  end_ms: number
  text: string
  voice_profile: 'Male' | 'Female' | string
  voice_effect?: string
  loading?: boolean
  has_audio?: boolean
  audio_duration_ms?: number | null
}

export interface ChunkMeta {
  chunk_index: number
  subtitle_num: number
  filename: string
  filepath: string
  start_time: number
  end_time: number
  duration: number
  srt_filename: string
  dubbed_audio_filename: string
  has_srt: boolean
  has_dubbed_audio: boolean
  has_no_background_audio?: boolean
  no_background_audio_path?: string
  entries_count: number
  entries?: SrtEntry[]
  dubbed_audio_path?: string
  dubbed_audio_version?: number
  isRegeneratingSub?: boolean
  isGeneratingAudio?: boolean
  tts_engine?: TtsEngine
}

export interface Project {
  id: string
  name: string
  original_video_path: string
  video_duration: number
  total_chunks: number
  created_at: string
  updated_at: string
  chunks: ChunkMeta[]
  has_background_audio?: boolean
  background_audio_path?: string
  has_audio_without_background?: boolean
  audio_without_background_path?: string
  is_extracting_background?: boolean
  background_extraction_error?: string | null
  background_device?: string
  background_device_name?: string
  background_vram_gb?: number
  background_progress?: string
  background_progress_percent?: number
  background_message?: string
}

export interface BackgroundStatusResponse {
  project_id: string
  has_background_audio: boolean
  background_audio_path: string
  has_audio_without_background?: boolean
  audio_without_background_path?: string
  is_extracting_background: boolean
  status: 'idle' | 'running' | 'completed' | 'error'
  error?: string | null
  progress?: string
  progress_percent?: number
  message?: string
  device?: string
  device_name?: string
  vram_gb?: number
}

export interface ProjectSummary {
  id: string
  name: string
  project_path: string
  original_video_path: string
  video_duration: number
  total_chunks: number
  has_background_audio?: boolean
  created_at: string
  updated_at: string
}

export interface AppSettings {
  base_dir: string
  gemini_api_key: string
  gemini_api_keys?: string[]
  gemini_model: string
  target_language: string
  male_voice: string
  female_voice: string
  chunk_target_seconds: number
  voxcpm_characters_dir?: string
  show_srt_time_columns?: boolean
}

declare global {
  interface Window {
    electronAPI?: {
      openVideoDialog: () => Promise<string | null>
      selectDirectoryDialog: () => Promise<string | null>
      openFolder: (path: string) => Promise<void>
      getSidecarPort: () => Promise<number>
      isElectron: boolean
    }
  }
}
