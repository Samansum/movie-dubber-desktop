import { ref } from 'vue'
import { api } from '../api/client'
import type { AppSettings } from '../types'

const showSrtTimeColumns = ref<boolean>(false)

export function useSettings() {
  async function loadSettings(): Promise<AppSettings | null> {
    try {
      const loaded = await api.getSettings()
      if (loaded) {
        showSrtTimeColumns.value = Boolean(loaded.show_srt_time_columns)
      }
      return loaded
    } catch (err) {
      console.warn('Could not load settings:', err)
      return null
    }
  }

  async function saveSettings(newSettings: AppSettings): Promise<void> {
    await api.updateSettings(newSettings)
    showSrtTimeColumns.value = Boolean(newSettings.show_srt_time_columns)
  }

  return {
    showSrtTimeColumns,
    loadSettings,
    saveSettings
  }
}
