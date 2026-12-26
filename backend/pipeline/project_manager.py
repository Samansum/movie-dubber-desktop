import os
import re
import json
import shutil
import subprocess
import threading
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional

from backend.config import get_settings
from backend.pipeline.audio_extractor import (
    extract_audio,
    chunk_audio_at_silence,
    get_media_duration,
    extract_background_audio,
    get_demucs_device_info,
    _run_cmd
)
from backend.pipeline.gemini_transcriber import (
    parse_srt,
    format_srt,
    transcribe_and_translate_chunk,
    fix_srt_entry_timestamps,
    ms_to_srt_time,
    srt_time_to_ms
)
from backend.pipeline.audio_aligner import build_chunk_dubbed_audio
from backend.pipeline.tts_engine import generate_tts_audio, SAMPLE_RATE

def sanitize_folder_name(name: str) -> str:
    """Removes invalid characters for Windows filesystem directory names."""
    sanitized = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return sanitized or "untitled_project"

class ProjectManager:
    def __init__(self, base_dir: Optional[str] = None):
        self.settings = get_settings()
        self.base_dir = Path(base_dir or self.settings.base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._bg_threads: Dict[str, threading.Thread] = {}
        self._bg_status: Dict[str, Dict[str, Any]] = {}
        self._bg_lock = threading.Lock()
        self._project_lock = threading.Lock()
        self._active_audio_jobs: set = set()
        self._jobs_lock = threading.Lock()

    def is_extracting_background(self, project_id: str) -> bool:
        """Returns True if a background extraction task is actively running for this project."""
        with self._bg_lock:
            thread = self._bg_threads.get(project_id)
            return thread is not None and thread.is_alive()

    def is_audio_processing(self, project_id: str) -> bool:
        """Returns True if background extraction or any chunk/entry audio generation is active for this project."""
        if self.is_extracting_background(project_id):
            return True
        with self._jobs_lock:
            prefix = f"{project_id}_"
            return any(k.startswith(prefix) for k in self._active_audio_jobs)

    def get_background_status(self, project_id: str) -> Dict[str, Any]:
        """Returns background extraction status for a project."""
        project_dir = self.base_dir / project_id
        bg_path = project_dir / "background_audio.wav"
        has_bg = bg_path.exists() and bg_path.stat().st_size > 0
        no_bg_path = project_dir / "audio_without_background.wav"
        has_no_bg = no_bg_path.exists() and no_bg_path.stat().st_size > 0

        with self._bg_lock:
            thread = self._bg_threads.get(project_id)
            is_running = thread is not None and thread.is_alive()
            st = self._bg_status.get(project_id, {})
            error = st.get("error")

            if is_running:
                status = "running"
            elif has_bg:
                status = "completed"
            elif error:
                status = "error"
            else:
                status = "idle"

            dev_info = get_demucs_device_info()
            return {
                "project_id": project_id,
                "has_background_audio": has_bg,
                "background_audio_path": str(bg_path) if has_bg else "",
                "has_audio_without_background": has_no_bg,
                "audio_without_background_path": str(no_bg_path) if has_no_bg else "",
                "is_extracting_background": is_running,
                "status": status,
                "error": error,
                "progress": st.get("progress"),
                "progress_percent": st.get("progress_percent", 0.0),
                "message": st.get("message"),
                "device": dev_info.get("device"),
                "device_name": dev_info.get("device_name"),
                "vram_gb": dev_info.get("vram_gb")
            }

    def ensure_background_audio(self, project_id: str, force: bool = False) -> None:
        """
        Starts extracting background audio from video into background_audio.wav
        and audio without background into audio_without_background.wav
        using Demucs if they don't already exist and is not already running.
        Runs asynchronously in a background thread so creating/opening projects is fast.
        If a previous run failed with an error, it will NOT retry unless force=True.
        """
        project_dir = self.base_dir / project_id
        if not project_dir.exists():
            return

        bg_path = project_dir / "background_audio.wav"
        no_bg_path = project_dir / "audio_without_background.wav"
        if bg_path.exists() and bg_path.stat().st_size > 0 and no_bg_path.exists() and no_bg_path.stat().st_size > 0 and not force:
            return

        with self._bg_lock:
            active_thread = self._bg_threads.get(project_id)
            if active_thread and active_thread.is_alive():
                return

            st = self._bg_status.get(project_id, {})
            # If extraction previously failed with an error, do not retry automatically to prevent infinite crash loops
            if st.get("status") == "error" and not force:
                return

            self._bg_status[project_id] = {"status": "running", "error": None}

            def _worker():
                try:
                    print(f"[Demucs] Starting background sound extraction for project '{project_id}'...")
                    self.extract_background_audio_sync(project_id)
                    with self._bg_lock:
                        self._bg_status[project_id] = {"status": "completed", "error": None}
                    print(f"[Demucs] Finished background sound extraction for project '{project_id}'.")
                except Exception as e:
                    err_msg = str(e)
                    print(f"[Demucs] Error extracting background audio for project '{project_id}': {err_msg}")
                    with self._bg_lock:
                        self._bg_status[project_id] = {"status": "error", "error": err_msg}
                finally:
                    with self._bg_lock:
                        self._bg_threads.pop(project_id, None)

            thread = threading.Thread(target=_worker, name=f"demucs-bg-{project_id}", daemon=True)
            self._bg_threads[project_id] = thread
            thread.start()

    def extract_background_audio_sync(self, project_id: str) -> str:
        """
        Synchronously extracts background audio and audio without background sound using Demucs,
        or waits for the currently running background thread to finish.
        """
        project_dir = self.base_dir / project_id
        bg_path = project_dir / "background_audio.wav"
        no_bg_path = project_dir / "audio_without_background.wav"
        if bg_path.exists() and bg_path.stat().st_size > 0 and no_bg_path.exists() and no_bg_path.stat().st_size > 0:
            return str(bg_path)

        with self._bg_lock:
            active_thread = self._bg_threads.get(project_id)

        # If a worker thread is running, wait for it
        if active_thread and active_thread.is_alive() and active_thread != threading.current_thread():
            active_thread.join()
            if bg_path.exists() and bg_path.stat().st_size > 0 and no_bg_path.exists() and no_bg_path.stat().st_size > 0:
                return str(bg_path)
            with self._bg_lock:
                st = self._bg_status.get(project_id, {})
                if st.get("error"):
                    raise RuntimeError(st.get("error"))

        project_json_path = project_dir / "project.json"
        video_path = ""
        chunk_paths = []
        chunks_meta = []
        if project_json_path.exists():
            try:
                with open(project_json_path, "r", encoding="utf-8") as f:
                    pdata = json.load(f)
                    video_path = pdata.get("original_video_path", "")
                    chunks_meta = pdata.get("chunks", [])
                    sorted_chunks = sorted(chunks_meta, key=lambda c: c.get("chunk_index", 0))
                    for c in sorted_chunks:
                        fpath = c.get("filepath", "")
                        if not fpath or not os.path.exists(fpath):
                            fpath = str(project_dir / "chunks" / c.get("filename", f"chunk_{c.get('chunk_index', 0)}.wav"))
                        if os.path.exists(fpath):
                            chunk_paths.append(fpath)
            except Exception:
                pass

        extracted_audio = project_dir / "extracted_audio.wav"
        input_source = str(extracted_audio) if (extracted_audio.exists() and extracted_audio.stat().st_size > 0) else video_path
        if not input_source or not os.path.exists(input_source):
            if chunk_paths and len(chunk_paths) > 0:
                input_source = chunk_paths[0]
            else:
                raise FileNotFoundError(f"No audio/video source found to extract background sound for {project_id}")

        def _on_progress(current_chunk: int, total_chunks: int, msg: str):
            with self._bg_lock:
                if project_id in self._bg_status:
                    pct = round((current_chunk / total_chunks) * 100, 1) if total_chunks > 0 else 0
                    self._bg_status[project_id]["progress"] = f"{current_chunk}/{total_chunks}"
                    self._bg_status[project_id]["progress_percent"] = pct
                    self._bg_status[project_id]["message"] = msg

        has_all_chunks = (len(chunk_paths) == len(chunks_meta) and len(chunk_paths) > 0)
        chunk_durations = [float(c.get("duration", 0.0)) for c in chunks_meta] if has_all_chunks else None
        extract_background_audio(
            input_audio_or_video_path=input_source,
            output_background_wav_path=str(bg_path),
            output_no_background_wav_path=str(no_bg_path),
            temp_dir=str(project_dir / "temp"),
            chunk_paths=chunk_paths if has_all_chunks else None,
            chunk_durations=chunk_durations,
            progress_callback=_on_progress
        )

        # Ensure all chunk audio without background files exist
        if no_bg_path.exists() and no_bg_path.stat().st_size > 0:
            chunks_dir = project_dir / "chunks"
            for ch in chunks_meta:
                idx = ch.get("chunk_index", 0)
                chunk_no_bg = chunks_dir / f"chunk_{idx}_no_bg.wav"
                if not (chunk_no_bg.exists() and chunk_no_bg.stat().st_size > 0):
                    start_t = float(ch.get("start_time", 0.0))
                    end_t = float(ch.get("end_time", start_t + float(ch.get("duration", 0.0))))
                    dur = max(0.0, end_t - start_t)
                    if dur > 0:
                        cmd = [
                            "ffmpeg", "-y",
                            "-ss", f"{start_t:.3f}",
                            "-t", f"{dur:.3f}",
                            "-i", str(no_bg_path),
                            "-c:a", "pcm_s16le",
                            "-ar", "44100",
                            "-ac", "2",
                            str(chunk_no_bg)
                        ]
                        try:
                            _run_cmd(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                        except Exception as e:
                            print(f"Error slicing audio without background for chunk {idx}: {e}")

        # Update project.json
        if project_json_path.exists():
            try:
                with open(project_json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                data["has_background_audio"] = True
                data["background_audio_path"] = str(bg_path)
                has_no_bg = no_bg_path.exists() and no_bg_path.stat().st_size > 0
                data["has_audio_without_background"] = has_no_bg
                data["audio_without_background_path"] = str(no_bg_path) if has_no_bg else ""
                data["updated_at"] = datetime.now().isoformat()
                chunks_dir = project_dir / "chunks"
                for ch in data.get("chunks", []):
                    idx = ch.get("chunk_index", 0)
                    ch_no_bg = chunks_dir / f"chunk_{idx}_no_bg.wav"
                    ch["has_no_background_audio"] = ch_no_bg.exists() and ch_no_bg.stat().st_size > 0
                    ch["no_background_audio_path"] = str(ch_no_bg) if ch["has_no_background_audio"] else ""
                with open(project_json_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
            except Exception as e:
                print(f"Error updating project.json after background extraction: {e}")

        return str(bg_path)

    def list_projects(self) -> List[Dict[str, Any]]:
        """Lists all existing projects in base_dir."""
        projects = []
        if not self.base_dir.exists():
            return []

        for item in self.base_dir.iterdir():
            if item.is_dir():
                project_json_path = item / "project.json"
                if project_json_path.exists():
                    try:
                        with open(project_json_path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            bg_file = item / "background_audio.wav"
                            has_bg = bg_file.exists() and bg_file.stat().st_size > 0
                            projects.append({
                                "id": item.name,
                                "name": data.get("name", item.name),
                                "project_path": str(item),
                                "original_video_path": data.get("original_video_path", ""),
                                "video_duration": data.get("video_duration", 0.0),
                                "total_chunks": data.get("total_chunks", 0),
                                "has_background_audio": has_bg,
                                "created_at": data.get("created_at", ""),
                                "updated_at": data.get("updated_at", "")
                            })
                    except Exception as e:
                        print(f"Error reading project {item}: {e}")

        # Sort recently modified first
        projects.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        return projects

    def create_project(self, video_path: str) -> Dict[str, Any]:
        """
        Creates a new project from a video file:
        - Creates folder in base_dir named after video
        - Extracts audio
        - Chunks audio into ~7 minute segments at silence boundaries
        - Saves project.json
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        video_file_name = Path(video_path).stem
        sanitized_name = sanitize_folder_name(video_file_name)
        
        project_dir = self.base_dir / sanitized_name
        # If folder exists already, use existing or add index
        if project_dir.exists() and (project_dir / "project.json").exists():
            # Project already exists, return existing
            return self.get_project(sanitized_name)
            
        project_dir.mkdir(parents=True, exist_ok=True)
        
        # Subdirectories
        chunks_dir = project_dir / "chunks"
        srts_dir = project_dir / "srts"
        tts_dir = project_dir / "tts"
        dubbed_chunks_dir = project_dir / "dubbed_chunks"
        temp_dir = project_dir / "temp"

        chunks_dir.mkdir(exist_ok=True)
        srts_dir.mkdir(exist_ok=True)
        tts_dir.mkdir(exist_ok=True)
        dubbed_chunks_dir.mkdir(exist_ok=True)
        temp_dir.mkdir(exist_ok=True)

        # 1. Get video duration
        video_duration = get_media_duration(video_path)

        # 2. Extract full audio
        extracted_audio_path = str(project_dir / "extracted_audio.wav")
        print(f"Extracting audio from {video_path}...")
        extract_audio(video_path, extracted_audio_path)

        # 3. Chunk audio at silence (~7 minutes)
        print(f"Chunking audio at silence boundaries...")
        chunks_meta = chunk_audio_at_silence(
            wav_path=extracted_audio_path,
            chunks_dir=str(chunks_dir),
            target_chunk_sec=float(self.settings.chunk_target_seconds),
            silence_thresh_db=float(self.settings.silence_threshold_db),
            min_silence_sec=float(self.settings.min_silence_duration)
        )

        now_str = datetime.now().isoformat()
        project_data = {
            "id": sanitized_name,
            "name": video_file_name,
            "original_video_path": video_path,
            "video_duration": video_duration,
            "created_at": now_str,
            "updated_at": now_str,
            "total_chunks": len(chunks_meta),
            "chunks": chunks_meta,
            "has_background_audio": False,
            "background_audio_path": ""
        }

        # Save project.json
        with open(project_dir / "project.json", "w", encoding="utf-8") as f:
            json.dump(project_data, f, indent=2)

        # Extract background sound from video into audio file if not exists, using demucs
        self.ensure_background_audio(sanitized_name)

        return self.get_project(sanitized_name)

    def get_project(self, project_id: str) -> Dict[str, Any]:
        """Loads a project and all its subtitle entries and chunk statuses."""
        project_dir = self.base_dir / project_id
        project_json_path = project_dir / "project.json"
        
        if not project_json_path.exists():
            raise FileNotFoundError(f"Project {project_id} not found.")

        # Ensure background sound is extracted using demucs if not exists and not in error
        self.ensure_background_audio(project_id, force=False)

        with open(project_json_path, "r", encoding="utf-8") as f:
            project_data = json.load(f)

        chunks_dir = project_dir / "chunks"
        srts_dir = project_dir / "srts"
        dubbed_dir = project_dir / "dubbed_chunks"

        bg_status = self.get_background_status(project_id)
        project_data["has_background_audio"] = bg_status["has_background_audio"]
        project_data["background_audio_path"] = bg_status["background_audio_path"]
        project_data["has_audio_without_background"] = bg_status.get("has_audio_without_background", False)
        project_data["audio_without_background_path"] = bg_status.get("audio_without_background_path", "")
        project_data["is_extracting_background"] = bg_status["is_extracting_background"]
        project_data["background_extraction_error"] = bg_status["error"]
        project_data["background_device"] = bg_status.get("device")
        project_data["background_device_name"] = bg_status.get("device_name")
        project_data["background_vram_gb"] = bg_status.get("vram_gb")
        project_data["background_progress"] = bg_status.get("progress")
        project_data["background_progress_percent"] = bg_status.get("progress_percent")
        project_data["background_message"] = bg_status.get("message")

        # Load subtitles for each chunk
        for chunk in project_data.get("chunks", []):
            srt_filename = chunk.get("srt_filename", f"subtitle_{chunk['subtitle_num']}.srt")
            srt_file_path = srts_dir / srt_filename
            
            chunk["has_srt"] = srt_file_path.exists()
            chunk["entries"] = []
            
            if srt_file_path.exists():
                try:
                    with open(srt_file_path, "r", encoding="utf-8") as sf:
                        content = sf.read()
                        entries = parse_srt(content, default_voice="Male")
                        ch_idx = chunk.get("chunk_index", 0)
                        entries = self._attach_entry_audio_meta(project_dir, ch_idx, entries)
                        chunk["entries"] = entries
                        chunk["entries_count"] = len(entries)
                except Exception as e:
                    print(f"Error loading SRT file {srt_file_path}: {e}")

            # Check dubbed audio file
            dubbed_file_path = dubbed_dir / chunk.get("dubbed_audio_filename", f"dubbed_chunk_{chunk['chunk_index']}.wav")
            chunk["has_dubbed_audio"] = dubbed_file_path.exists() and dubbed_file_path.stat().st_size > 0
            chunk["dubbed_audio_path"] = str(dubbed_file_path) if chunk["has_dubbed_audio"] else ""

            # Check chunk audio without background file
            ch_idx = chunk.get("chunk_index", 0)
            no_bg_file = chunks_dir / f"chunk_{ch_idx}_no_bg.wav"
            chunk["has_no_background_audio"] = no_bg_file.exists() and no_bg_file.stat().st_size > 0
            chunk["no_background_audio_path"] = str(no_bg_file) if chunk["has_no_background_audio"] else ""

        return project_data

    def delete_project(self, project_id: str) -> bool:
        """Deletes project directory and frees up all space."""
        project_dir = self.base_dir / project_id
        if project_dir.exists() and project_dir.is_dir():
            shutil.rmtree(project_dir)
            return True
        return False

    def _attach_entry_audio_meta(
        self,
        project_dir: Path,
        chunk_index: int,
        entries: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Attaches has_audio and audio_duration_ms (from cached 24kHz PCM) to each entry."""
        temp_dir = project_dir / "temp"
        tts_dir = project_dir / "tts"
        for idx, entry in enumerate(entries):
            entry_id = entry.get("id", idx + 1)
            pcm_path = temp_dir / f"entry_{chunk_index}_{entry_id}.pcm"
            mp3_path = tts_dir / f"chunk_{chunk_index}_entry_{entry_id}.mp3"

            has_audio = False
            audio_duration_ms: Optional[int] = None

            if pcm_path.exists() and pcm_path.stat().st_size > 0:
                pcm_size = pcm_path.stat().st_size
                audio_duration_ms = int(round((pcm_size // 2) * 1000.0 / float(SAMPLE_RATE)))
                has_audio = True
            elif mp3_path.exists() and mp3_path.stat().st_size > 100:
                has_audio = True

            entry["has_audio"] = has_audio
            entry["audio_duration_ms"] = audio_duration_ms
        return entries

    def get_chunk_entry_audio_meta(self, project_id: str, chunk_index: int) -> Dict[int, Dict[str, Any]]:
        """Returns {entry_id: {has_audio, audio_duration_ms}} for all cached entry files in a chunk."""
        project_dir = self.base_dir / project_id
        temp_dir = project_dir / "temp"
        tts_dir = project_dir / "tts"
        meta: Dict[int, Dict[str, Any]] = {}

        if temp_dir.exists():
            prefix = f"entry_{chunk_index}_"
            for p in temp_dir.glob(f"{prefix}*.pcm"):
                stem_rest = p.stem[len(prefix):]
                if stem_rest.isdigit():
                    eid = int(stem_rest)
                    size = p.stat().st_size
                    if size > 0:
                        meta[eid] = {
                            "has_audio": True,
                            "audio_duration_ms": int(round((size // 2) * 1000.0 / float(SAMPLE_RATE))),
                        }

        if tts_dir.exists():
            prefix = f"chunk_{chunk_index}_entry_"
            for p in tts_dir.glob(f"{prefix}*.mp3"):
                stem_rest = p.stem[len(prefix):]
                if stem_rest.isdigit():
                    eid = int(stem_rest)
                    if eid not in meta and p.stat().st_size > 100:
                        meta[eid] = {"has_audio": True, "audio_duration_ms": None}

        return meta

    def save_chunk_entries(
        self,
        project_id: str,
        chunk_index: int,
        entries: List[Dict[str, Any]],
        preserve_overlap: bool = False,
    ) -> Dict[str, Any]:
        """Saves updated SRT entries for a chunk."""
        project_dir = self.base_dir / project_id
        srts_dir = project_dir / "srts"
        srts_dir.mkdir(exist_ok=True)
        
        subtitle_num = chunk_index + 1
        srt_file_path = srts_dir / f"subtitle_{subtitle_num}.srt"

        if preserve_overlap:
            fixed_entries = []
            for idx, e in enumerate(entries):
                item = dict(e)
                s_ms = item.get("start_ms")
                if s_ms is None and item.get("start"):
                    s_ms = srt_time_to_ms(str(item["start"]))
                s_ms = max(0, int(round(float(s_ms or 0))))

                e_ms = item.get("end_ms")
                if e_ms is None and item.get("end"):
                    e_ms = srt_time_to_ms(str(item["end"]))
                e_ms = int(round(float(e_ms if e_ms is not None else s_ms + 1000)))
                if e_ms <= s_ms:
                    e_ms = s_ms + 100

                item["id"] = item.get("id", idx + 1)
                item["start_ms"] = s_ms
                item["end_ms"] = e_ms
                item["start"] = ms_to_srt_time(s_ms)
                item["end"] = ms_to_srt_time(e_ms)
                fixed_entries.append(item)
        else:
            # Apply sequential timestamp corrections (Rules 1-4)
            fixed_entries = fix_srt_entry_timestamps(entries)

        fixed_entries = self._attach_entry_audio_meta(project_dir, chunk_index, fixed_entries)

        srt_content = format_srt(fixed_entries)
        with open(srt_file_path, "w", encoding="utf-8") as f:
            f.write(srt_content)

        # Update project.json updated_at under thread lock
        project_json_path = project_dir / "project.json"
        if project_json_path.exists():
            with self._project_lock:
                try:
                    with open(project_json_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data["updated_at"] = datetime.now().isoformat()
                    for ch in data.get("chunks", []):
                        if ch.get("chunk_index") == chunk_index:
                            ch["entries_count"] = len(fixed_entries)
                            ch["has_srt"] = True
                    with open(project_json_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
                except Exception as e:
                    print(f"Error updating project.json in save_chunk_entries: {e}")

        return {"success": True, "entries_count": len(fixed_entries), "entries": fixed_entries}

    def import_chunk_srt(
        self,
        project_id: str,
        chunk_index: int,
        srt_content: str
    ) -> Dict[str, Any]:
        """Parses raw SRT content, saves it to the chunk's SRT file, and returns normalized entries."""
        if not srt_content or not srt_content.strip():
            raise ValueError("SRT content is empty.")

        entries = parse_srt(srt_content, default_voice="Male")
        if not entries:
            raise ValueError("No valid SRT entries found in the provided SRT content.")

        return self.save_chunk_entries(project_id, chunk_index, entries)

    def regenerate_chunk_subtitle(
        self,
        project_id: str,
        chunk_index: int
    ) -> List[Dict[str, Any]]:
        """
        Transcribes and translates chunk audio again with Gemini
        and saves updated subtitle (srt) file.
        Uses audio without background sound instead of original chunk audio when available.
        """
        # If background sound extraction is actively running, wait for it so we can use audio without background
        if self.is_extracting_background(project_id):
            print(f"[Transcribe] Background extraction is in progress for project '{project_id}'; waiting for it to finish to use audio without background...")
            with self._bg_lock:
                active_thread = self._bg_threads.get(project_id)
            if active_thread and active_thread.is_alive() and active_thread != threading.current_thread():
                active_thread.join()

        settings = get_settings()
        project_dir = self.base_dir / project_id
        chunks_dir = project_dir / "chunks"
        chunk_path = chunks_dir / f"chunk_{chunk_index}.wav"
        
        if not chunk_path.exists():
            raise FileNotFoundError(f"Chunk audio not found: {chunk_path}")

        # Check for chunk audio without background
        no_bg_chunk_path = chunks_dir / f"chunk_{chunk_index}_no_bg.wav"
        if not (no_bg_chunk_path.exists() and no_bg_chunk_path.stat().st_size > 0):
            # If chunk file without background does not exist yet, check if project-level audio_without_background.wav exists
            no_bg_full = project_dir / "audio_without_background.wav"
            if not (no_bg_full.exists() and no_bg_full.stat().st_size > 0):
                for alt_name in ["no_background_audio.wav", "vocals_audio.wav", "vocals.wav"]:
                    alt_p = project_dir / alt_name
                    if alt_p.exists() and alt_p.stat().st_size > 0:
                        no_bg_full = alt_p
                        break

            if no_bg_full.exists() and no_bg_full.stat().st_size > 0:
                start_t, end_t = 0.0, 0.0
                project_json_path = project_dir / "project.json"
                if project_json_path.exists():
                    try:
                        with open(project_json_path, "r", encoding="utf-8") as f:
                            pj_data = json.load(f)
                        for ch in pj_data.get("chunks", []):
                            if ch.get("chunk_index") == chunk_index:
                                start_t = float(ch.get("start_time", 0.0))
                                end_t = float(ch.get("end_time", start_t + float(ch.get("duration", 0.0))))
                                break
                    except Exception:
                        pass
                
                dur = max(0.0, end_t - start_t)
                if dur > 0:
                    slice_cmd = [
                        "ffmpeg", "-y",
                        "-ss", f"{start_t:.3f}",
                        "-t", f"{dur:.3f}",
                        "-i", str(no_bg_full),
                        "-c:a", "pcm_s16le",
                        "-ar", "44100",
                        "-ac", "2",
                        str(no_bg_chunk_path)
                    ]
                    try:
                        _run_cmd(slice_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                    except Exception as ex:
                        print(f"Failed to slice audio without background for chunk {chunk_index}: {ex}")

        # Use audio without background if available, otherwise fallback to original chunk audio
        if no_bg_chunk_path.exists() and no_bg_chunk_path.stat().st_size > 0:
            target_audio = str(no_bg_chunk_path)
            print(f"[Transcribe] Using audio without background sound for chunk {chunk_index}: {target_audio}")
        else:
            target_audio = str(chunk_path)
            print(f"[Transcribe] Audio without background sound not available, using original chunk audio for chunk {chunk_index}: {target_audio}")

        srts_dir = project_dir / "srts"
        srts_dir.mkdir(exist_ok=True)
        subtitle_num = chunk_index + 1
        srt_file_path = srts_dir / f"subtitle_{subtitle_num}.srt"

        entries = transcribe_and_translate_chunk(
            audio_path=target_audio,
            api_key=settings.gemini_api_key,
            api_keys=settings.gemini_api_keys,
            target_language=settings.target_language,
            model_name=settings.gemini_model,
            default_voice="Male",
            output_srt_path=str(srt_file_path)
        )

        self.save_chunk_entries(project_id, chunk_index, entries)
        return entries

    def generate_chunk_audio(
        self,
        project_id: str,
        chunk_index: int,
        force: bool = False,
        max_workers: int = 10,
        tts_engine: str = "edge-tts",
        default_character: Optional[str] = None,
    ) -> str:
        """
        Generates individual SRT entries audio with multi-threading,
        then combines them into chunk dubbed audio using parallel tempo adjustment and numpy assembly.
        """
        job_key = f"{project_id}_chunk_{chunk_index}"
        with self._jobs_lock:
            self._active_audio_jobs.add(job_key)
        try:
            settings = get_settings()
            project_dir = self.base_dir / project_id
            project_json_path = project_dir / "project.json"

            if not project_dir.exists():
                raise FileNotFoundError(f"Project {project_id} not found.")

            duration = 420.0
            if project_json_path.exists():
                with self._project_lock:
                    try:
                        with open(project_json_path, "r", encoding="utf-8") as f:
                            pdata = json.load(f)
                        for ch in pdata.get("chunks", []):
                            if ch.get("chunk_index") == chunk_index:
                                duration = float(ch.get("duration", 420.0))
                                break
                    except Exception as e:
                        print(f"Error reading chunk duration from project.json: {e}")

            # Read only the target chunk's SRT file
            srts_dir = project_dir / "srts"
            subtitle_num = chunk_index + 1
            srt_file_path = srts_dir / f"subtitle_{subtitle_num}.srt"

            if not srt_file_path.exists():
                raise ValueError(f"No subtitle entries found for chunk {chunk_index} ({srt_file_path.name}). Please transcribe first.")

            try:
                with open(srt_file_path, "r", encoding="utf-8") as sf:
                    content = sf.read()
                entries = parse_srt(content, default_voice="Male")
            except Exception as e:
                raise ValueError(f"Failed to read SRT file {srt_file_path}: {e}")

            if not entries:
                raise ValueError(f"No subtitle entries found for chunk {chunk_index}. Please transcribe first.")

            tts_dir = project_dir / "tts"
            dubbed_dir = project_dir / "dubbed_chunks"
            temp_dir = project_dir / "temp"

            output_dubbed_path = str(dubbed_dir / f"dubbed_chunk_{chunk_index}.wav")

            build_chunk_dubbed_audio(
                chunk_index=chunk_index,
                chunk_duration_sec=duration,
                srt_entries=entries,
                tts_dir=str(tts_dir),
                output_dubbed_path=output_dubbed_path,
                temp_dir=str(temp_dir),
                male_voice=settings.male_voice,
                female_voice=settings.female_voice,
                force_tts=force,
                max_workers=max_workers,
                gain_db=getattr(settings, "chunk_audio_gain_db", 10.0),
                tts_engine=tts_engine,
                default_character=default_character,
            )

            # Update chunk status in project.json under lock
            if project_json_path.exists():
                with self._project_lock:
                    try:
                        with open(project_json_path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        data["updated_at"] = datetime.now().isoformat()
                        for ch in data.get("chunks", []):
                            if ch.get("chunk_index") == chunk_index:
                                ch["has_dubbed_audio"] = True
                                ch["dubbed_audio_filename"] = f"dubbed_chunk_{chunk_index}.wav"
                        with open(project_json_path, "w", encoding="utf-8") as f:
                            json.dump(data, f, indent=2)
                    except Exception as e:
                        print(f"Error updating project.json after chunk audio generation: {e}")

            return output_dubbed_path
        finally:
            with self._jobs_lock:
                self._active_audio_jobs.discard(job_key)

    def regenerate_entry_audio(
        self,
        project_id: str,
        chunk_index: int,
        entry_id: int,
        text: str,
        voice_profile: str,
        tts_engine: str = "edge-tts",
        default_character: Optional[str] = None,
        voice_effect: Optional[str] = None,
    ) -> str:
        """Regenerates a single SRT entry audio file with Edge-TTS or VoxCPM2."""
        job_key = f"{project_id}_entry_{chunk_index}_{entry_id}"
        with self._jobs_lock:
            self._active_audio_jobs.add(job_key)
        try:
            settings = get_settings()
            project_dir = self.base_dir / project_id
            tts_dir = project_dir / "tts"
            temp_dir = project_dir / "temp"
            tts_dir.mkdir(exist_ok=True)
            temp_dir.mkdir(exist_ok=True)
            
            entry_tts_path = str(tts_dir / f"chunk_{chunk_index}_entry_{entry_id}.mp3")
            entry_pcm_path = str(temp_dir / f"entry_{chunk_index}_{entry_id}.pcm")
            
            from backend.pipeline.voxcpm_engine import generate_voxcpm_audio, is_voxcpm_character_tag
            from backend.pipeline.voice_effects import extract_effect_tag, normalize_voice_effect

            resolved_effect = normalize_voice_effect(
                voice_effect if voice_effect is not None else extract_effect_tag(text)
            )

            char_tag = is_voxcpm_character_tag(text, voice_profile)
            if char_tag:
                generate_voxcpm_audio(
                    text=text,
                    output_path=entry_tts_path,
                    voice_profile=voice_profile,
                    default_character=char_tag or default_character,
                    pcm_path=entry_pcm_path,
                    voice_effect=resolved_effect,
                )
            else:
                generate_tts_audio(
                    text=text,
                    output_path=entry_tts_path,
                    voice_profile=voice_profile,
                    custom_male=settings.male_voice,
                    custom_female=settings.female_voice,
                    pcm_path=entry_pcm_path,
                    voice_effect=resolved_effect,
                )

            # If chunk dubbed audio already exists, re-align chunk so the newly regenerated audio is embedded immediately
            dubbed_file = project_dir / "dubbed_chunks" / f"dubbed_chunk_{chunk_index}.wav"
            if dubbed_file.exists():
                try:
                    self.generate_chunk_audio(
                        project_id,
                        chunk_index,
                        force=False,
                        tts_engine=tts_engine,
                        default_character=default_character,
                    )
                except Exception as e:
                    print(f"Warning: Failed to update chunk dubbed audio after regenerating entry {entry_id}: {e}")

            return entry_tts_path
        finally:
            with self._jobs_lock:
                self._active_audio_jobs.discard(job_key)

    def get_entry_preview_audio_path(
        self,
        project_id: str,
        chunk_index: int,
        entry_id: int,
        voice_effect: Optional[str] = None,
    ) -> str:
        """
        Returns the path to an entry's preview audio, applying the requested voice_effect
        on-demand to the cached dry TTS .mp3 without regenerating TTS.
        """
        from backend.pipeline.tts_engine import SAMPLE_RATE, find_ffmpeg
        from backend.pipeline.voice_effects import apply_voice_effect, normalize_voice_effect

        project_dir = self.base_dir / project_id
        entry_tts_path = project_dir / "tts" / f"chunk_{chunk_index}_entry_{entry_id}.mp3"
        if not entry_tts_path.exists() or entry_tts_path.stat().st_size <= 100:
            raise FileNotFoundError(f"Dry TTS audio not found for chunk {chunk_index} entry {entry_id}")

        effect = normalize_voice_effect(voice_effect)
        if effect == "none":
            return str(entry_tts_path)

        preview_dir = project_dir / "temp"
        preview_dir.mkdir(exist_ok=True)
        preview_path = preview_dir / f"preview_chunk_{chunk_index}_entry_{entry_id}_{effect}.mp3"

        needs_render = (
            not preview_path.exists()
            or preview_path.stat().st_size <= 100
            or preview_path.stat().st_mtime < entry_tts_path.stat().st_mtime
        )
        if needs_render:
            apply_voice_effect(
                find_ffmpeg(),
                str(entry_tts_path),
                str(preview_path),
                effect,
                SAMPLE_RATE,
            )

        return str(preview_path)

    def clear_chunk_cache(self, project_id: str, chunk_index: int) -> Dict[str, Any]:
        """
        Deletes cached TTS and temp PCM files for a single SRT chunk so all entries
        in that chunk can be freshly regenerated.
        """
        project_dir = self.base_dir / project_id
        if not project_dir.exists():
            raise FileNotFoundError(f"Project {project_id} not found.")

        deleted_files = 0
        freed_bytes = 0

        tts_dir = project_dir / "tts"
        if tts_dir.exists():
            for item in tts_dir.glob(f"chunk_{chunk_index}_entry_*"):
                if item.is_file():
                    try:
                        freed_bytes += item.stat().st_size
                        item.unlink()
                        deleted_files += 1
                    except Exception as e:
                        print(f"Error removing cached tts file {item}: {e}")

        temp_dir = project_dir / "temp"
        if temp_dir.exists():
            for pattern in (f"chunk_{chunk_index}_entry_*", f"adj_chunk_{chunk_index}_entry_*"):
                for item in temp_dir.glob(pattern):
                    if item.is_file():
                        try:
                            freed_bytes += item.stat().st_size
                            item.unlink()
                            deleted_files += 1
                        except Exception as e:
                            print(f"Error removing cached temp file {item}: {e}")

        dubbed_file = project_dir / "dubbed_chunks" / f"dubbed_chunk_{chunk_index}.wav"
        if dubbed_file.exists() and dubbed_file.is_file():
            try:
                freed_bytes += dubbed_file.stat().st_size
                dubbed_file.unlink()
                deleted_files += 1
            except Exception as e:
                print(f"Error removing chunk dubbed audio {dubbed_file}: {e}")

        project_json_path = project_dir / "project.json"
        if project_json_path.exists():
            with self._project_lock:
                try:
                    with open(project_json_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data["updated_at"] = datetime.now().isoformat()
                    for ch in data.get("chunks", []):
                        if ch.get("chunk_index") == chunk_index:
                            ch["has_dubbed_audio"] = False
                    with open(project_json_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
                except Exception as e:
                    print(f"Error updating project.json after clearing chunk cache: {e}")

        return {
            "success": True,
            "chunk_index": chunk_index,
            "deleted_files": deleted_files,
            "freed_bytes": freed_bytes,
        }

    def clear_project_cache(self, project_id: str) -> Dict[str, Any]:
        """
        Deletes all files inside the temp and tts directories under the project directory.
        Re-creates empty temp and tts directories so subsequent operations can use them.
        """
        project_dir = self.base_dir / project_id
        if not project_dir.exists():
            raise FileNotFoundError(f"Project {project_id} not found.")

        deleted_files = 0
        freed_bytes = 0

        for dirname in ["temp", "tts"]:
            target_dir = project_dir / dirname
            if target_dir.exists():
                for item in list(target_dir.iterdir()):
                    try:
                        if item.is_file() or item.is_symlink():
                            freed_bytes += item.stat().st_size
                            item.unlink()
                            deleted_files += 1
                        elif item.is_dir():
                            for sub_file in item.rglob('*'):
                                if sub_file.is_file():
                                    freed_bytes += sub_file.stat().st_size
                                    deleted_files += 1
                            shutil.rmtree(item, ignore_errors=True)
                    except Exception as e:
                        print(f"Error removing cached file {item}: {e}")
            else:
                target_dir.mkdir(parents=True, exist_ok=True)

        # Re-ensure empty directories exist
        (project_dir / "temp").mkdir(parents=True, exist_ok=True)
        (project_dir / "tts").mkdir(parents=True, exist_ok=True)

        return {
            "success": True,
            "project_id": project_id,
            "deleted_files": deleted_files,
            "freed_bytes": freed_bytes
        }
