import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('electronAPI', {
  openVideoDialog: () => ipcRenderer.invoke('dialog:open-video'),
  selectDirectoryDialog: () => ipcRenderer.invoke('dialog:select-directory'),
  openFolder: (path: string) => ipcRenderer.invoke('shell:open-folder', path),
  getSidecarPort: () => ipcRenderer.invoke('sidecar:get-port'),
  isElectron: true
})
