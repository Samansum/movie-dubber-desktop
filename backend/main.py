import os
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional

# Ensure UTF-8 stdout/stderr on Windows to avoid charmap codec UnicodeEncodeErrors
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from fastapi import FastAPI, HTTPException, Query, Request, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.config import get_settings, save_settings, AppSettings
from backend.pipeline.project_manager import ProjectManager
from backend.pipeline.video_exporter import export_final_video

app = FastAPI(title="Video Dubber Sidecar API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

pm = ProjectManager()

# Models
class CreateProjectRequest(BaseModel):
    video_path: str

class UpdateEntriesRequest(BaseModel):
    chunk_index: int
    entries: List[Dict[str, Any]]

class RegenerateSubtitleRequest(BaseModel):
    chunk_index: int

class GenerateChunkAudioRequest(BaseModel):
    chunk_index: int

class RegenerateEntryAudioRequest(BaseModel):
    chunk_index: int
    entry_id: int
    text: str
    voice_profile: str = "Male"

class ExportRequest(BaseModel):
    output_dir: str
    output_filename: Optional[str] = None

@app.get("/api/health")
def health():
    return {"status": "ok", "app": "Video Dubber Sidecar"}

@app.get("/api/settings")
def get_current_settings():
    return get_settings().model_dump()

@app.post("/api/settings")
def update_settings(settings: AppSettings):
    save_settings(settings)
    global pm
    pm = ProjectManager(settings.base_dir)
    return {"success": True, "settings": settings.model_dump()}

@app.get("/api/projects")
def list_projects():
    try:
        return pm.list_projects()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/projects/create")
def create_project(req: CreateProjectRequest):
    try:
        if not os.path.exists(req.video_path):
            raise HTTPException(status_code=400, detail=f"File does not exist: {req.video_path}")
        project = pm.create_project(req.video_path)
        return project
    except Exception as e:
        print(f"Error creating project: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    try:
        return pm.get_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    try:
        success = pm.delete_project(project_id)
        if not success:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/projects/{project_id}/save-entries")
def save_entries(project_id: str, req: UpdateEntriesRequest):
    try:
        res = pm.save_chunk_entries(project_id, req.chunk_index, req.entries)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/projects/{project_id}/regenerate-subtitle")
def regenerate_subtitle(project_id: str, req: RegenerateSubtitleRequest):
    try:
        entries = pm.regenerate_chunk_subtitle(project_id, req.chunk_index)
        return {"success": True, "entries": entries}
    except Exception as e:
        print(f"Error regenerating subtitle: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/projects/{project_id}/generate-chunk-audio")
def generate_chunk_audio(project_id: str, req: GenerateChunkAudioRequest):
    try:
        path = pm.generate_chunk_audio(project_id, req.chunk_index)
        return {"success": True, "dubbed_audio_path": path}
    except Exception as e:
        print(f"Error generating chunk audio: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/projects/{project_id}/regenerate-entry-audio")
def regenerate_entry_audio(project_id: str, req: RegenerateEntryAudioRequest):
    try:
        path = pm.regenerate_entry_audio(
            project_id=project_id,
            chunk_index=req.chunk_index,
            entry_id=req.entry_id,
            text=req.text,
            voice_profile=req.voice_profile
        )
        return {"success": True, "audio_path": path}
    except Exception as e:
        print(f"Error regenerating entry audio: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/projects/{project_id}/export")
def export_project(project_id: str, req: ExportRequest):
    try:
        project = pm.get_project(project_id)
        original_video = project.get("original_video_path", "")
        if not os.path.exists(original_video):
            raise HTTPException(status_code=400, detail="Original video file does not exist.")

        project_dir = Path(pm.base_dir) / project_id
        temp_dir = str(project_dir / "temp")

        # Collect or generate dubbed audio for each chunk
        dubbed_paths = []
        for ch in project.get("chunks", []):
            idx = ch["chunk_index"]
            dubbed_file = project_dir / "dubbed_chunks" / f"dubbed_chunk_{idx}.wav"
            
            # If not yet generated, generate now
            if not dubbed_file.exists() or dubbed_file.stat().st_size == 0:
                print(f"Generating missing dubbed audio for chunk {idx}...")
                pm.generate_chunk_audio(project_id, idx)
                
            dubbed_paths.append(str(dubbed_file))

        output_filename = req.output_filename or f"{project.get('name', project_id)}_dubbed.mp4"
        final_video_path = export_final_video(
            original_video_path=original_video,
            chunk_dubbed_paths=dubbed_paths,
            output_dir=req.output_dir,
            output_filename=output_filename,
            temp_dir=temp_dir
        )

        return {
            "success": True,
            "exported_file": final_video_path
        }
    except Exception as e:
        print(f"Error exporting project: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/media/stream")
async def stream_media(request: Request, path: str = Query(...)):
    """
    HTTP Range streaming endpoint for video and audio playback.
    Enables seeking in HTML5 video and audio players.
    """
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Media file not found")

    file_size = os.path.getsize(path)
    range_header = request.headers.get("range")

    # Determine content-type
    ext = Path(path).suffix.lower()
    content_types = {
        ".mp4": "video/mp4",
        ".mkv": "video/webm",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".ogg": "audio/ogg"
    }
    content_type = content_types.get(ext, "application/octet-stream")

    if range_header:
        # Example range: "bytes=1000-2000" or "bytes=1000-"
        bytes_prefix = "bytes="
        if not range_header.startswith(bytes_prefix):
            raise HTTPException(status_code=400, detail="Invalid Range header")
            
        range_spec = range_header[len(bytes_prefix):]
        parts = range_spec.split("-")
        start = int(parts[0]) if parts[0] else 0
        end = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
        end = min(end, file_size - 1)
        chunk_size = end - start + 1

        def iterfile():
            with open(path, "rb") as f:
                f.seek(start)
                bytes_left = chunk_size
                while bytes_left > 0:
                    read_bytes = min(bytes_left, 1024 * 1024)
                    data = f.read(read_bytes)
                    if not data:
                        break
                    bytes_left -= len(data)
                    yield data

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_size),
            "Content-Type": content_type,
        }
        return StreamingResponse(iterfile(), status_code=206, headers=headers)
    else:
        def iterfile():
            with open(path, "rb") as f:
                while chunk := f.read(1024 * 1024):
                    yield chunk

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Content-Type": content_type,
        }
        return StreamingResponse(iterfile(), headers=headers)

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8765))
    uvicorn.run("backend.main:app", host="127.0.0.1", port=port, log_level="info")
