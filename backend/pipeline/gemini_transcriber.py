import os
import re
from typing import List, Dict, Any, Optional
from google import genai
from google.genai import types

def ms_to_srt_time(ms: int) -> str:
    """Converts milliseconds to HH:MM:SS,mmm"""
    hours = ms // 3600000
    ms %= 3600000
    minutes = ms // 60000
    ms %= 60000
    seconds = ms // 1000
    millis = ms % 1000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"

def srt_time_to_ms(srt_time: str) -> int:
    """Converts HH:MM:SS,mmm or HH:MM:SS.mmm to milliseconds"""
    srt_time = srt_time.strip().replace(".", ",")
    parts = srt_time.split(":")
    if len(parts) == 3:
        h = int(parts[0])
        m = int(parts[1])
        s_parts = parts[2].split(",")
        s = int(s_parts[0])
        ms = int(s_parts[1]) if len(s_parts) > 1 else 0
        return (h * 3600 + m * 60 + s) * 1000 + ms
    elif len(parts) == 2:
        m = int(parts[0])
        s_parts = parts[1].split(",")
        s = int(s_parts[0])
        ms = int(s_parts[1]) if len(s_parts) > 1 else 0
        return (m * 60 + s) * 1000 + ms
    return 0

def parse_srt(srt_text: str, default_voice: str = "Male") -> List[Dict[str, Any]]:
    """
    Parses standard SRT content into a structured list of entries.
    """
    entries = []
    blocks = re.split(r"\n\s*\n", srt_text.strip())
    
    entry_id = 1
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
            
        time_line_idx = -1
        for idx, line in enumerate(lines):
            if "-->" in line:
                time_line_idx = idx
                break
                
        if time_line_idx == -1:
            continue
            
        time_line = lines[time_line_idx]
        text_lines = lines[time_line_idx + 1:]
        text = " ".join(text_lines).strip()
        
        parts = time_line.split("-->")
        if len(parts) != 2:
            continue
            
        start_str = parts[0].strip()
        end_str = parts[1].strip()
        
        start_ms = srt_time_to_ms(start_str)
        end_ms = srt_time_to_ms(end_str)
        
        if end_ms <= start_ms:
            end_ms = start_ms + 1000
            end_str = ms_to_srt_time(end_ms)
            
        entries.append({
            "id": entry_id,
            "start": start_str,
            "end": end_str,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": text,
            "voice_profile": default_voice
        })
        entry_id += 1
        
    return entries

def format_srt(entries: List[Dict[str, Any]]) -> str:
    """Formats a list of entries back into valid SRT text."""
    lines = []
    for idx, entry in enumerate(entries, start=1):
        lines.append(str(idx))
        start = entry.get("start") or ms_to_srt_time(entry.get("start_ms", 0))
        end = entry.get("end") or ms_to_srt_time(entry.get("end_ms", 1000))
        lines.append(f"{start} --> {end}")
        lines.append(entry.get("text", "").strip())
        lines.append("")
    return "\n".join(lines)

def transcribe_and_translate_chunk(
    audio_path: str,
    api_key: str,
    target_language: str = "English",
    model_name: str = "gemini-2.5-flash",
    default_voice: str = "Male"
) -> List[Dict[str, Any]]:
    """
    Sends an audio chunk to Gemini to transcribe and translate into target language as SRT.
    """
    if not api_key:
        raise ValueError("Gemini API key is required. Please set it in Settings.")

    client = genai.Client(api_key=api_key)

    prompt = f"""You are a professional audio transcriber and translator.
Please listen carefully to this audio segment.
1. Transcribe the spoken dialogue.
2. Translate the dialogue accurately into {target_language}.
3. Provide the output strictly in standard SRT (SubRip) subtitle format.
4. Timestamps MUST be relative to the beginning of this audio segment, starting from 00:00:00,000.
5. Keep subtitle entries concise (around 2-6 seconds per entry) so speech timing is well synchronized.
6. Do NOT include markdown code blocks, backticks, commentary, or extra text. Output ONLY the SRT content.
"""

    # Upload audio file to Gemini Files API
    print(f"Uploading {audio_path} to Gemini...")
    audio_file = client.files.upload(file=audio_path)
    
    try:
        print(f"Calling Gemini model {model_name}...")
        response = client.models.generate_content(
            model=model_name,
            contents=[audio_file, prompt]
        )
        
        raw_text = response.text or ""
        # Strip code fences if model enclosed in ```srt ... ```
        clean_text = re.sub(r"^```[a-zA-Z]*\n", "", raw_text.strip())
        clean_text = re.sub(r"\n```$", "", clean_text.strip())
        
        entries = parse_srt(clean_text, default_voice=default_voice)
        return entries
    finally:
        try:
            client.files.delete(name=audio_file.name)
        except Exception as e:
            print(f"Error cleaning up uploaded Gemini file: {e}")
