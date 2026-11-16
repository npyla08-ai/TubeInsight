"""Bodhan AI Speech-to-Text and Document OCR integration for Indian languages."""
import base64
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path
from dotenv import load_dotenv
import requests
import yt_dlp
import imageio_ffmpeg

logger = logging.getLogger('tubeinsight.bodhan')

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / '.env'
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=True)

VENV_BIN = ROOT / '.venv' / 'bin'
if VENV_BIN.exists():
    os.environ['PATH'] = f"{VENV_BIN}:{os.environ.get('PATH', '')}"

BODHAN_API_BASE = 'https://api.bodhan.ai/v1'

# Language mapping for Bodhan AI Indic-Transcribe
BODHAN_LANGUAGE_MAP = {
    'Telugu': 'Telugu',
    'Hindi': 'Hindi',
    'Tamil': 'Tamil',
    'Kannada': 'Kannada',
    'Malayalam': 'Malayalam',
    'Bengali': 'Bengali',
    'Marathi': 'Marathi',
    'Gujarati': 'Gujarati',
    'Punjabi': 'Punjabi',
    'Odia': 'Odia',
    'Assamese': 'Assamese',
    'Urdu': 'Urdu',
    'Nepali': 'Nepali',
    'Sanskrit': 'Sanskrit',
    'Konkani': 'Konkani',
    'Bodo': 'Bodo',
    'Dogri': 'Dogri',
    'Kashmiri': 'Kashmiri',
    'Sindhi': 'Sindhi',
    'Santali': 'Santali',
    'Manipuri': 'Manipuri',
    'Maithili': 'Maithili',
    'English': 'English',
}


def _get_ffmpeg_executable() -> str:
    """Find the best available ffmpeg binary."""
    try:
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    venv_ffmpeg = VENV_BIN / 'ffmpeg'
    if venv_ffmpeg.exists():
        return str(venv_ffmpeg)
    return 'ffmpeg'


def get_bodhan_stt_key(api_key: str | None = None) -> str | None:
    """Resolve Bodhan Speech-to-Text API key."""
    key = (api_key or '').strip()
    if not key:
        key = os.environ.get('BODHAN_STT_API_KEY') or os.environ.get('BODHAN_API_KEY')
    if not key and ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
        key = os.environ.get('BODHAN_STT_API_KEY') or os.environ.get('BODHAN_API_KEY')
    return key


def get_bodhan_ocr_key(api_key: str | None = None) -> str | None:
    """Resolve Bodhan Document OCR API key."""
    key = (api_key or '').strip()
    if not key:
        key = os.environ.get('BODHAN_OCR_API_KEY') or os.environ.get('BODHAN_API_KEY')
    if not key and ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
        key = os.environ.get('BODHAN_OCR_API_KEY') or os.environ.get('BODHAN_API_KEY')
    return key


def _clean_transcript(text: str) -> str:
    """Strip trailing filler characters, noise markers, and redundant whitespace."""
    if not text:
        return ''
    # Strip Bodhan trailing Odia filler sign \u0B44
    text = text.replace('\u0B44', '')
    # Normalize excessive whitespace
    text = re.sub(r'[ \t]+', ' ', text)
    return text.strip()


def transcribe_audio_file(file_path: str, language: str | None = None,
                          api_key: str | None = None) -> str:
    """Transcribe a local audio file using Bodhan AI indic-transcribe model."""
    token = get_bodhan_stt_key(api_key)
    if not token:
        raise ValueError('BODHAN_STT_API_KEY not configured. Set BODHAN_STT_API_KEY or BODHAN_API_KEY in your environment.')

    url = f"{BODHAN_API_BASE}/audio/transcriptions"
    headers = {'Authorization': f'Bearer {token}'}

    lang_param = BODHAN_LANGUAGE_MAP.get(language) if language else None

    data = {'model': 'indic-transcribe'}
    if lang_param and lang_param != 'English':
        data['language'] = lang_param

    with open(file_path, 'rb') as f:
        files = {'file': (os.path.basename(file_path), f, 'audio/wav')}
        resp = requests.post(url, headers=headers, data=data, files=files, timeout=45)

    if resp.status_code != 200:
        raise RuntimeError(f"Bodhan AI STT failed with status {resp.status_code}: {resp.text}")

    result = resp.json()
    raw_text = result.get('text', '')
    return _clean_transcript(raw_text)


def transcribe_youtube_with_bodhan(url: str, language: str | None = None,
                                   api_key: str | None = None,
                                   max_duration_seconds: int = 600) -> str:
    """Extract audio from YouTube and transcribe with Bodhan AI using chunked requests."""
    token = get_bodhan_stt_key(api_key)
    if not token:
        raise ValueError('BODHAN_STT_API_KEY not configured. Set BODHAN_STT_API_KEY or BODHAN_API_KEY in your environment.')

    ffmpeg_bin = _get_ffmpeg_executable()
    lang_param = BODHAN_LANGUAGE_MAP.get(language) if language else None

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_tmpl = os.path.join(tmpdir, 'full_audio.%(ext)s')
        ydl_opts = {
            'format': 'bestaudio/best',
            'outtmpl': raw_tmpl,
            'quiet': True,
            'no_warnings': True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            total_duration = info.get('duration', 60) or 60
            raw_file = ydl.prepare_filename(info)

        if not os.path.exists(raw_file):
            for f in os.listdir(tmpdir):
                if f.startswith('full_audio.'):
                    raw_file = os.path.join(tmpdir, f)
                    break

        if not os.path.exists(raw_file):
            raise FileNotFoundError("Could not extract audio track from YouTube video")

        duration_to_process = min(total_duration, max_duration_seconds)
        chunk_size = 25  # 25-second chunks well within Bodhan's 30s limit
        transcripts = []
        last_error = None
        start = 0
        idx = 0

        while start < duration_to_process:
            end = min(start + chunk_size, duration_to_process)
            chunk_dur = end - start
            chunk_wav = os.path.join(tmpdir, f'chunk_{idx}.wav')

            # Convert slice to 16kHz mono WAV (pcm_s16le)
            cmd = [
                ffmpeg_bin, '-y', '-ss', str(start), '-t', str(chunk_dur),
                '-i', raw_file, '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', chunk_wav
            ]
            subprocess.run(cmd, check=True, capture_output=True)

            if os.path.exists(chunk_wav) and os.path.getsize(chunk_wav) > 1000:
                try:
                    chunk_text = transcribe_audio_file(chunk_wav, language=language, api_key=token)
                    if chunk_text:
                        transcripts.append(chunk_text)
                except Exception as ce:
                    logger.warning("Bodhan AI STT chunk %s (%ss) failed: %s", idx, start, ce)
                    last_error = ce

            start += chunk_size
            idx += 1

        if not transcripts:
            if last_error:
                raise last_error
            raise RuntimeError("Bodhan AI could not transcribe audio or no speech was detected")

        return '\n'.join(transcripts)


def _extract_text_with_gemini_vision(image_bytes: bytes, mime_type: str = 'image/png',
                                     prompt: str | None = None) -> str:
    """Fallback OCR using Gemini Vision model when Bodhan OCR fails on complex/truncated frames."""
    api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key and ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
        api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key:
        return ''
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        instruction = prompt or "Extract all code, text, recipes, tables, ingredients, and instructions visible on this screen faithfully into Markdown."
        candidate_models = [
            os.environ.get('GEMINI_MODEL', 'gemini-3.5-flash'),
            'gemini-3.5-flash-lite',
            'gemini-3.8-flash',
            'gemini-2.0-flash'
        ]
        for m in candidate_models:
            try:
                resp = client.models.generate_content(
                    model=m,
                    contents=[
                        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                        instruction
                    ]
                )
                if resp.text and resp.text.strip():
                    return resp.text.strip()
            except Exception:
                continue
        return ''
    except Exception as ge:
        logger.warning("Gemini Vision OCR fallback failed: %s", ge)
        return ''


def extract_text_from_image(image_bytes: bytes, mime_type: str = 'image/png',
                            api_key: str | None = None,
                            prompt: str | None = None) -> str:
    """Extract structured text / Markdown from an image using Bodhan AI with Gemini Vision fallback."""
    token = get_bodhan_ocr_key(api_key)
    instruction = prompt or "Extract all text, recipe notes, ingredients, tables, and instructions from this image faithfully into Markdown."

    last_error_str = None
    if token:
        b64_str = base64.b64encode(image_bytes).decode('utf-8')
        data_url = f"data:{mime_type};base64,{b64_str}"
        headers = {
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json'
        }
        payload = {
            'model': 'indic-ocr',
            'messages': [
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'image_url',
                            'image_url': {'url': data_url}
                        },
                        {
                            'type': 'text',
                            'text': instruction
                        }
                    ]
                }
            ]
        }
        try:
            resp = requests.post(
                f"{BODHAN_API_BASE}/chat/completions",
                headers=headers,
                json=payload,
                timeout=25
            )
            if resp.status_code == 200:
                result = resp.json()
                choices = result.get('choices', [])
                if choices:
                    content = choices[0].get('message', {}).get('content', '')
                    if content and content.strip():
                        return content.strip()
            else:
                last_error_str = f"Bodhan AI OCR status {resp.status_code}: {resp.text}"
                logger.warning(last_error_str)
        except Exception as e:
            last_error_str = str(e)
            logger.warning("Bodhan AI OCR error: %s", e)

    # Seamless fallback to Gemini Vision OCR
    fallback = _extract_text_with_gemini_vision(image_bytes, mime_type=mime_type, prompt=instruction)
    if fallback:
        return fallback

    if last_error_str:
        raise RuntimeError(f"OCR failed: {last_error_str}")
    if not token:
        raise ValueError('BODHAN_OCR_API_KEY not configured. Set BODHAN_OCR_API_KEY in your environment.')
    return ''


def extract_text_from_image_file(file_path: str, api_key: str | None = None,
                                 prompt: str | None = None) -> str:
    """Extract text from an image file on disk."""
    ext = os.path.splitext(file_path)[1].lower().lstrip('.')
    mime_map = {
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'webp': 'image/webp',
        'gif': 'image/gif',
    }
    mime_type = mime_map.get(ext, 'image/png')
    with open(file_path, 'rb') as f:
        data = f.read()
    return extract_text_from_image(data, mime_type=mime_type, api_key=api_key, prompt=prompt)


def extract_text_from_video_frames(url: str, max_frames: int = 5,
                                   api_key: str | None = None,
                                   max_duration_seconds: int = 600) -> str:
    """Extract key video frames and transcribe on-screen text, code, and recipe cards using OCR."""
    ffmpeg_bin = _get_ffmpeg_executable()
    with tempfile.TemporaryDirectory() as tmpdir:
        out_tmpl = os.path.join(tmpdir, 'video.%(ext)s')
        ydl_opts = {
            'format': 'worstvideo[height>=360]/worstvideo[height>=240]/worst',
            'outtmpl': out_tmpl,
            'quiet': True,
            'no_warnings': True
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                raw_file = ydl.prepare_filename(info)
                duration = info.get('duration', 30) or 30
        except Exception as e:
            logger.warning("Could not download video track for video frame OCR: %s", e)
            return ''

        if not os.path.exists(raw_file):
            for f in os.listdir(tmpdir):
                if f.startswith('video.'):
                    raw_file = os.path.join(tmpdir, f)
                    break

        if not os.path.exists(raw_file):
            return ''

        duration_to_scan = min(duration, max_duration_seconds)
        num_frames = min(max(max_frames, 2), 4)
        timestamps = [int(duration_to_scan * (i + 1) / (num_frames + 1)) for i in range(num_frames)]

        def process_frame(ts):
            frame_jpg = os.path.join(tmpdir, f'frame_{ts}.jpg')
            cmd = [ffmpeg_bin, '-y', '-ss', str(ts), '-i', raw_file, '-vframes', '1', frame_jpg]
            try:
                subprocess.run(cmd, capture_output=True, check=True)
            except Exception:
                return ts, ''
            if os.path.exists(frame_jpg) and os.path.getsize(frame_jpg) > 1000:
                try:
                    txt = extract_text_from_image_file(
                        frame_jpg,
                        api_key=api_key,
                        prompt="Extract all code, text, recipes, tables, ingredients, and instructions visible on this screen faithfully into Markdown."
                    )
                    return ts, txt.strip()
                except Exception as fe:
                    logger.warning("Frame OCR at %ss failed: %s", ts, fe)
            return ts, ''

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(timestamps), 4)) as executor:
            results = list(executor.map(process_frame, timestamps))

        results.sort(key=lambda x: x[0])
        ocr_sections = []
        seen_texts = set()
        for ts, txt in results:
            if not txt or len(txt) <= 5:
                continue
            norm = re.sub(r'\s+', ' ', txt)
            if norm not in seen_texts:
                seen_texts.add(norm)
                ocr_sections.append(f"--- On-Screen Visual Frame at {ts}s ---\n{txt}")

        return '\n\n'.join(ocr_sections)
