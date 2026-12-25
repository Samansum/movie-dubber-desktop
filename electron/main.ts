import { app, BrowserWindow, ipcMain, dialog, shell, protocol } from 'electron'
import path from 'path'
import fs from 'fs'
import { Readable } from 'stream'
import { spawn, ChildProcess } from 'child_process'
import http from 'http'
import { pathToFileURL } from 'url'

const MEDIA_MIME_TYPES: Record<string, string> = {
  '.mp4': 'video/mp4',
  '.mkv': 'video/webm',
  '.webm': 'video/webm',
  '.mov': 'video/quicktime',
  '.avi': 'video/x-msvideo',
  '.wav': 'audio/wav',
  '.mp3': 'audio/mpeg',
  '.ogg': 'audio/ogg',
  '.aac': 'audio/aac',
  '.flac': 'audio/flac',
  '.m4a': 'audio/mp4'
}

// Register privileged custom media scheme for zero-latency, direct-from-disk streaming
protocol.registerSchemesAsPrivileged([
  {
    scheme: 'media',
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      stream: true,
      bypassCSP: true,
      corsEnabled: true
    }
  }
])

let mainWindow: BrowserWindow | null = null
let pythonProcess: ChildProcess | null = null
const SIDECAR_PORT = 8765

const isDev = process.env.NODE_ENV === 'development' || !app.isPackaged

function startPythonSidecar(): Promise<boolean> {
  return new Promise((resolve) => {
    // First check if sidecar is already running and healthy
    const preCheck = http.get(`http://127.0.0.1:${SIDECAR_PORT}/api/health`, (res) => {
      if (res.statusCode === 200) {
        console.log('[Sidecar] Python backend is already running and healthy!')
        resolve(true)
        return
      }
      launchProcess()
    })
    preCheck.on('error', () => {
      launchProcess()
    })

    const launchProcess = () => {
      const isWindows = process.platform === 'win32'
      const projectRoot = isDev ? app.getAppPath() : path.resolve(process.resourcesPath)
      
      // Path to virtual environment python executable
      const venvPython = isWindows
        ? path.join(projectRoot, 'backend', '.venv', 'Scripts', 'python.exe')
        : path.join(projectRoot, 'backend', '.venv', 'bin', 'python')

      const pythonScript = path.join(projectRoot, 'backend', 'main.py')

      console.log(`[Sidecar] Launching Python backend from: ${venvPython}`)
      console.log(`[Sidecar] Script: ${pythonScript}`)

      const env = {
        ...process.env,
        PORT: String(SIDECAR_PORT),
        PYTHONPATH: projectRoot,
        PYTHONIOENCODING: 'utf-8',
        PYTHONUTF8: '1'
      }

      try {
        pythonProcess = spawn(venvPython, [pythonScript], {
          cwd: projectRoot,
          env
        })

        pythonProcess.stdout?.on('data', (data) => {
          console.log(`[Python stdout] ${data.toString().trim()}`)
        })

        pythonProcess.stderr?.on('data', (data) => {
          console.error(`[Python stderr] ${data.toString().trim()}`)
        })

        pythonProcess.on('close', (code) => {
          console.log(`[Sidecar] Python process exited with code ${code}`)
        })
      } catch (err) {
        console.error('[Sidecar] Failed to spawn Python process:', err)
        resolve(false)
        return
      }

      // Health check polling
      const startTime = Date.now()
      const checkHealth = () => {
        const req = http.get(`http://127.0.0.1:${SIDECAR_PORT}/api/health`, (res) => {
          if (res.statusCode === 200) {
            console.log('[Sidecar] Python backend is ready and healthy!')
            resolve(true)
          } else {
            retry()
          }
        })
        req.on('error', () => {
          retry()
        })
      }

      const retry = () => {
        if (Date.now() - startTime > 15000) {
          console.warn('[Sidecar] Python backend health check timed out. Continuing anyway...')
          resolve(false)
        } else {
          setTimeout(checkHealth, 300)
        }
      }

      setTimeout(checkHealth, 500)
    }
  })
}

function stopPythonSidecar() {
  if (pythonProcess) {
    console.log('[Sidecar] Stopping Python backend process...')
    if (process.platform === 'win32') {
      try {
        spawn('taskkill', ['/pid', String(pythonProcess.pid), '/f', '/t'])
      } catch (e) {
        pythonProcess.kill()
      }
    } else {
      pythonProcess.kill('SIGTERM')
    }
    pythonProcess = null
  }
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1080,
    minHeight: 700,
    backgroundColor: '#0c0d0e',
    title: 'Video Dubber',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      webSecurity: false // allow loading local streaming media smoothly
    }
  })

  mainWindow.setMenuBarVisibility(false)

  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL) => {
    console.error(`[Electron] Failed to load ${validatedURL}: ${errorDescription} (${errorCode})`)
    if (validatedURL.includes('5173') && mainWindow) {
      console.log('[Electron] Dev server failed to load, falling back to built renderer...')
      mainWindow.loadFile(path.join(__dirname, '../renderer/index.html'))
    }
  })

  if (isDev) {
    const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))
    const loadViteWithRetry = async (retries = 20) => {
      for (let i = 0; i < retries; i++) {
        try {
          try {
            await mainWindow?.loadURL('http://127.0.0.1:5173')
          } catch {
            await mainWindow?.loadURL('http://localhost:5173')
          }
          console.log('[Electron] Successfully loaded Vite dev server!')
          return
        } catch (e) {
          console.log(`[Electron] Waiting for Vite dev server (attempt ${i + 1}/${retries})...`)
          await sleep(500)
        }
      }
      console.warn('[Electron] Could not reach Vite dev server, falling back to local built files...')
      await mainWindow?.loadFile(path.join(__dirname, '../renderer/index.html'))
    }
    await loadViteWithRetry()
  } else {
    await mainWindow.loadFile(path.join(__dirname, '../renderer/index.html'))
  }

  mainWindow.on('closed', () => {
    mainWindow = null
  })
}

// IPC Handlers
ipcMain.handle('dialog:open-video', async () => {
  if (!mainWindow) return null
  const result = await dialog.showOpenDialog(mainWindow, {
    title: 'Select Video File to Dub',
    properties: ['openFile'],
    filters: [
      { name: 'Video Files', extensions: ['mp4', 'mkv', 'mov', 'avi', 'webm', 'flv'] },
      { name: 'All Files', extensions: ['*'] }
    ]
  })
  if (result.canceled || result.filePaths.length === 0) {
    return null
  }
  return result.filePaths[0]
})

ipcMain.handle('dialog:select-directory', async () => {
  if (!mainWindow) return null
  const result = await dialog.showOpenDialog(mainWindow, {
    title: 'Select Output Folder',
    properties: ['openDirectory', 'createDirectory']
  })
  if (result.canceled || result.filePaths.length === 0) {
    return null
  }
  return result.filePaths[0]
})

ipcMain.handle('shell:open-folder', async (_event, folderPath: string) => {
  if (folderPath) {
    await shell.openPath(folderPath)
  }
})

ipcMain.handle('sidecar:get-port', () => {
  return SIDECAR_PORT
})

app.whenReady().then(async () => {
  // Direct-from-disk streaming protocol handler with HTTP 206 Range support for video/audio seeking
  protocol.handle('media', (request) => {
    try {
      const url = new URL(request.url)
      let filePath = decodeURIComponent(url.pathname)
      if (process.platform === 'win32') {
        if (/^\/[a-zA-Z]:/.test(filePath)) {
          filePath = filePath.slice(1)
        }
      }
      filePath = path.normalize(filePath)

      if (!fs.existsSync(filePath)) {
        return new Response('Media file not found', { status: 404 })
      }

      const stat = fs.statSync(filePath)
      const fileSize = stat.size
      const ext = path.extname(filePath).toLowerCase()
      const mimeType = MEDIA_MIME_TYPES[ext] || 'application/octet-stream'
      const rangeHeader = request.headers.get('range')

      if (rangeHeader) {
        // Parse range: e.g. "bytes=12345-" or "bytes=12345-67890"
        const match = rangeHeader.match(/bytes=(\d+)-(\d*)/)
        if (match) {
          const start = parseInt(match[1], 10)
          const end = match[2] ? parseInt(match[2], 10) : fileSize - 1
          const chunkEnd = Math.min(end, fileSize - 1)
          const chunkSize = Math.max(0, chunkEnd - start + 1)

          const stream = fs.createReadStream(filePath, { start, end: chunkEnd })
          return new Response(Readable.toWeb(stream) as any, {
            status: 206,
            headers: {
              'Content-Range': `bytes ${start}-${chunkEnd}/${fileSize}`,
              'Accept-Ranges': 'bytes',
              'Content-Length': String(chunkSize),
              'Content-Type': mimeType,
              'Cache-Control': 'no-store, no-cache, must-revalidate',
              'Access-Control-Allow-Origin': '*'
            }
          })
        }
      }

      // Default stream with Accept-Ranges
      const stream = fs.createReadStream(filePath)
      return new Response(Readable.toWeb(stream) as any, {
        status: 200,
        headers: {
          'Accept-Ranges': 'bytes',
          'Content-Length': String(fileSize),
          'Content-Type': mimeType,
          'Cache-Control': 'no-store, no-cache, must-revalidate',
          'Access-Control-Allow-Origin': '*'
        }
      })
    } catch (err) {
      console.error('[Protocol media] Error handling request:', err)
      return new Response('Error loading media', { status: 500 })
    }
  })

  await startPythonSidecar()
  await createWindow()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow()
    }
  })
})

app.on('window-all-closed', () => {
  stopPythonSidecar()
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

app.on('before-quit', () => {
  stopPythonSidecar()
})
