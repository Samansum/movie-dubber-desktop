import os
import sys
import anyio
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

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from litestar import Litestar, Request, delete, get, post
from litestar.config.cors import CORSConfig
from litestar.exceptions import HTTPException
from litestar.openapi.config import OpenAPIConfig
from litestar.response import Stream
from pydantic import BaseModel

from backend.config import get_settings, save_settings, AppSettings
from backend.pipeline.project_manager import ProjectManager
from backend.pipeline.video_exporter import export_final_video
from backend.pipeline.voxcpm_engine import list_character_voices

pm = ProjectManager()

# Models
class CreateProjectRequest(BaseModel):
    video_path: str

class UpdateEntriesRequest(BaseModel):
    chunk_index: int
    entries: List[Dict[str, Any]]
    preserve_overlap: bool = False

class ImportSrtRequest(BaseModel):
    chunk_index: int
    srt_content: str

class RegenerateSubtitleRequest(BaseModel):
    chunk_index: int

class GenerateChunkAudioRequest(BaseModel):
    chunk_index: int
    force: bool = False
    tts_engine: str = "edge-tts"
    default_character: Optional[str] = None

class RegenerateEntryAudioRequest(BaseModel):
    chunk_index: int
    entry_id: int
    text: str
    voice_profile: str = "Male"
    tts_engine: str = "edge-tts"
    default_character: Optional[str] = None
    voice_effect: Optional[str] = None

class ClearChunkCacheRequest(BaseModel):
    chunk_index: int

class ExportRequest(BaseModel):
    output_dir: str
    output_filename: Optional[str] = None
    include_background: bool = True

class ExtractBackgroundRequest(BaseModel):
    force: bool = True

@get("/api/health", sync_to_thread=False)
def health() -> Dict[str, str]:
    return {"status": "ok", "app": "Video Dubber Sidecar"}

@get("/api/settings", sync_to_thread=False)
def get_current_settings() -> Dict[str, Any]:
    return get_settings().model_dump()

@post("/api/settings", status_code=200, sync_to_thread=False)
def update_settings(data: AppSettings) -> Dict[str, Any]:
    save_settings(data)
    global pm
    pm = ProjectManager(data.base_dir)
    return {"success": True, "settings": data.model_dump()}

@get("/api/projects", sync_to_thread=True)
def list_projects() -> List[Dict[str, Any]]:
    try:
        return pm.list_projects()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/create", status_code=200, sync_to_thread=True)
def create_project(data: CreateProjectRequest) -> Dict[str, Any]:
    try:
        if not os.path.exists(data.video_path):
            raise HTTPException(status_code=400, detail=f"File does not exist: {data.video_path}")
        project = pm.create_project(data.video_path)
        return project
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error creating project: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@get("/api/projects/{project_id:str}", sync_to_thread=True)
def get_project(project_id: str) -> Dict[str, Any]:
    try:
        return pm.get_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@delete("/api/projects/{project_id:str}", status_code=200, sync_to_thread=True)
def delete_project(project_id: str) -> Dict[str, Any]:
    try:
        success = pm.delete_project(project_id)
        if not success:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"success": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/save-entries", status_code=200, sync_to_thread=True)
def save_entries(project_id: str, data: UpdateEntriesRequest) -> Dict[str, Any]:
    try:
        res = pm.save_chunk_entries(
            project_id,
            data.chunk_index,
            data.entries,
            preserve_overlap=data.preserve_overlap,
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/import-srt", status_code=200, sync_to_thread=True)
def import_srt(project_id: str, data: ImportSrtRequest) -> Dict[str, Any]:
    try:
        return pm.import_chunk_srt(project_id, data.chunk_index, data.srt_content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"Error importing SRT: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/regenerate-subtitle", status_code=200, sync_to_thread=True)
def regenerate_subtitle(project_id: str, data: RegenerateSubtitleRequest) -> Dict[str, Any]:
    try:
        entries = pm.regenerate_chunk_subtitle(project_id, data.chunk_index)
        return {"success": True, "entries": entries}
    except Exception as e:
        print(f"Error regenerating subtitle: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/generate-chunk-audio", status_code=200, sync_to_thread=True)
def generate_chunk_audio(project_id: str, data: GenerateChunkAudioRequest) -> Dict[str, Any]:
    try:
        path = pm.generate_chunk_audio(
            project_id,
            data.chunk_index,
            force=data.force,
            tts_engine=data.tts_engine,
            default_character=data.default_character,
        )
        entry_audio_meta = pm.get_chunk_entry_audio_meta(project_id, data.chunk_index)
        return {"success": True, "dubbed_audio_path": path, "entry_audio_meta": entry_audio_meta}
    except Exception as e:
        print(f"Error generating chunk audio: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/regenerate-entry-audio", status_code=200, sync_to_thread=True)
def regenerate_entry_audio(project_id: str, data: RegenerateEntryAudioRequest) -> Dict[str, Any]:
    try:
        path = pm.regenerate_entry_audio(
            project_id=project_id,
            chunk_index=data.chunk_index,
            entry_id=data.entry_id,
            text=data.text,
            voice_profile=data.voice_profile,
            tts_engine=data.tts_engine,
            default_character=data.default_character,
            voice_effect=data.voice_effect,
        )
        entry_audio_meta = pm.get_chunk_entry_audio_meta(project_id, data.chunk_index)
        return {
            "success": True,
            "audio_path": path,
            "entry_audio_meta": entry_audio_meta,
        }
    except Exception as e:
        print(f"Error regenerating entry audio: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@get("/api/projects/{project_id:str}/preview-entry-audio")
async def preview_entry_audio(
    request: Request,
    project_id: str,
    chunk_index: int,
    entry_id: int,
    voice_effect: Optional[str] = None,
) -> Stream:
    try:
        preview_path = await anyio.to_thread.run_sync(
            pm.get_entry_preview_audio_path,
            project_id,
            chunk_index,
            entry_id,
            voice_effect,
        )
        return await _stream_media_file(request, preview_path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        print(f"Error previewing entry audio: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@get("/api/voxcpm/characters", sync_to_thread=True)
def get_voxcpm_characters() -> Dict[str, Any]:
    try:
        characters = list_character_voices()
        return {"characters": characters}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/clear-chunk-cache", status_code=200, sync_to_thread=True)
def clear_chunk_cache(project_id: str, data: ClearChunkCacheRequest) -> Dict[str, Any]:
    try:
        if pm.is_audio_processing(project_id):
            raise HTTPException(
                status_code=409,
                detail="Cannot clear cache while audio processing is in progress"
            )
        return pm.clear_chunk_cache(project_id, data.chunk_index)
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found")
    except Exception as e:
        print(f"Error clearing chunk cache: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@get("/api/projects/{project_id:str}/background-status", status_code=200, sync_to_thread=True)
def get_project_background_status(project_id: str) -> Dict[str, Any]:
    try:
        return pm.get_background_status(project_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/extract-background", status_code=200, sync_to_thread=True)
def extract_project_background(project_id: str, data: Optional[ExtractBackgroundRequest] = None) -> Dict[str, Any]:
    try:
        force = data.force if data is not None else True
        pm.ensure_background_audio(project_id, force=force)
        return pm.get_background_status(project_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/export", status_code=200, sync_to_thread=True)
def export_project(project_id: str, data: ExportRequest) -> Dict[str, Any]:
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
            dubbed_filename = ch.get("dubbed_audio_filename") or f"dubbed_chunk_{idx}.wav"
            dubbed_file = project_dir / "dubbed_chunks" / dubbed_filename
            
            # If the srt group already has chunk audio, reuse it directly without running audio process again
            has_chunk_audio = (ch.get("has_dubbed_audio") and dubbed_file.exists()) or (dubbed_file.exists() and dubbed_file.stat().st_size > 0)
            if not has_chunk_audio:
                print(f"Generating dubbed audio for chunk {idx}...")
                pm.generate_chunk_audio(project_id, idx)
                
            dubbed_paths.append(str(dubbed_file))

        # Check background audio inclusion
        bg_audio_path = None
        if data.include_background:
            candidate_bg = project_dir / "background_audio.wav"
            if candidate_bg.exists() and candidate_bg.stat().st_size > 0:
                bg_audio_path = str(candidate_bg)
            else:
                print(f"Background audio requested for export, ensuring extraction with demucs...")
                try:
                    bg_audio_path = pm.extract_background_audio_sync(project_id)
                except Exception as ex:
                    print(f"Warning: Failed to extract background audio for export: {ex}")
                    bg_audio_path = None

        output_filename = data.output_filename or f"{project.get('name', project_id)}_dubbed.mp4"
        final_video_path = export_final_video(
            original_video_path=original_video,
            chunk_dubbed_paths=dubbed_paths,
            output_dir=data.output_dir,
            output_filename=output_filename,
            temp_dir=temp_dir,
            background_audio_path=bg_audio_path
        )

        return {
            "success": True,
            "exported_file": final_video_path
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error exporting project: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@post("/api/projects/{project_id:str}/clear-cache", status_code=200, sync_to_thread=True)
def clear_cache(project_id: str) -> Dict[str, Any]:
    try:
        if pm.is_audio_processing(project_id):
            raise HTTPException(
                status_code=409,
                detail="Cannot clear cache while audio processing is in progress"
            )
        result = pm.clear_project_cache(project_id)
        return result
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found")
    except Exception as e:
        print(f"Error clearing project cache: {e}")
        raise HTTPException(status_code=500, detail=str(e))

async def _stream_media_file(request: Request, path: str) -> Stream:
    """
    HTTP Range streaming helper for video and audio playback.
    Enables seeking in HTML5 video and audio players with non-blocking async chunk streaming.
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
        ".ogg": "audio/ogg",
        ".aac": "audio/aac",
        ".flac": "audio/flac"
    }
    content_type = content_types.get(ext, "application/octet-stream")

    STREAM_CHUNK_SIZE = 512 * 1024  # 512 KB non-blocking chunks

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
        chunk_size = max(0, end - start + 1)

        async def iterfile():
            async with await anyio.open_file(path, "rb") as f:
                await f.seek(start)
                bytes_left = chunk_size
                while bytes_left > 0:
                    read_bytes = min(bytes_left, STREAM_CHUNK_SIZE)
                    buf = await f.read(read_bytes)
                    if not buf:
                        break
                    bytes_left -= len(buf)
                    yield buf

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_size),
            "Cache-Control": "no-store, no-cache, must-revalidate",
        }
        return Stream(iterfile(), status_code=206, headers=headers, media_type=content_type)
    else:
        async def iterfile():
            async with await anyio.open_file(path, "rb") as f:
                while chunk := await f.read(STREAM_CHUNK_SIZE):
                    yield chunk

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Cache-Control": "no-store, no-cache, must-revalidate",
        }
        return Stream(iterfile(), status_code=200, headers=headers, media_type=content_type)


@get("/api/media/stream")
async def stream_media(request: Request, path: str) -> Stream:
    return await _stream_media_file(request, path)

cors_config = CORSConfig(
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app = Litestar(
    route_handlers=[
        health,
        get_current_settings,
        update_settings,
        list_projects,
        create_project,
        get_project,
        delete_project,
        save_entries,
        import_srt,
        regenerate_subtitle,
        generate_chunk_audio,
        regenerate_entry_audio,
        preview_entry_audio,
        get_voxcpm_characters,
        clear_chunk_cache,
        get_project_background_status,
        extract_project_background,
        export_project,
        clear_cache,
        stream_media,
    ],
    cors_config=cors_config,
    openapi_config=OpenAPIConfig(
        title="Video Dubber Sidecar API",
        version="1.0.0",
    ),
)

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8765))
    uvicorn.run("backend.main:app", host="127.0.0.1", port=port, log_level="info", reload=False)
