"""Transcript helper. YouTube can block requests or lack a transcript."""
import json
import re
import urllib.request
from youtube_transcript_api import YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled, VideoUnavailable

# Language code mapping for regional and global languages
LANGUAGE_CODES = {
    'Telugu': 'te', 'Hindi': 'hi', 'English': 'en', 'Tamil': 'ta',
    'Kannada': 'kn', 'Malayalam': 'ml', 'Bengali': 'bn', 'Marathi': 'mr',
    'Gujarati': 'gu', 'Punjabi': 'pa', 'Odia': 'or', 'Urdu': 'ur',
    'Assamese': 'as', 'Nepali': 'ne', 'Sanskrit': 'sa', 'Konkani': 'kok',
    'Spanish': 'es', 'French': 'fr', 'German': 'de', 'Portuguese': 'pt',
    'Russian': 'ru', 'Chinese': 'zh', 'Japanese': 'ja', 'Korean': 'ko',
    'Arabic': 'ar', 'Indonesian': 'id', 'Vietnamese': 'vi', 'Thai': 'th',
    'Turkish': 'tr',
}

COMMON_CODES = [
    'en', 'hi', 'te', 'ta', 'kn', 'ml', 'bn', 'mr', 'gu', 'pa', 'or', 'ur', 'as',
    'ne', 'sa', 'kok', 'es', 'fr', 'de', 'pt', 'ru', 'zh', 'ja', 'ko', 'ar',
]


def get_video_description_fallback(video_id: str) -> str | None:
    """Fetch video title and description from YouTube when transcripts are disabled."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept-Language': 'en-US,en;q=0.9',
    }
    title, author, desc = '', '', ''

    # 1. Try oEmbed for clean title and channel
    try:
        req = urllib.request.Request(
            f'https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json',
            headers=headers
        )
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.loads(r.read().decode('utf-8'))
            title, author = d.get('title', ''), d.get('author_name', '')
    except Exception:
        pass

    # 2. Try fetching video page HTML for shortDescription
    try:
        req = urllib.request.Request(f'https://www.youtube.com/watch?v={video_id}', headers=headers)
        with urllib.request.urlopen(req, timeout=8) as r:
            html = r.read().decode('utf-8', errors='ignore')
            m = re.search(r'\"shortDescription\":\"(.*?)\"', html)
            if m:
                desc = json.loads('\"' + m.group(1) + '\"')
    except Exception:
        pass

    if len(desc.strip()) >= 30:
        header = f"Video Title: {title}\nChannel: {author}\n\n" if title else ""
        return f"{header}Video Description & Details:\n{desc.strip()}"
    elif len(title.strip()) > 0:
        return f"Video Title: {title}\nChannel: {author}\nDescription:\n{desc.strip()}"

    return None


def is_transcript_usable(text: str) -> bool:
    """Check if a transcript contains sufficient meaningful speech rather than garbage noise tags."""
    if not text or len(text.strip()) < 250:
        return False
    words = [w for w in text.split() if w.strip()]
    if len(words) < 60:
        return False
    # Check for noise tags common in broken auto-captions (e.g. [screaming] [laughter] [foreign speech])
    noise_pattern = r'\[(laughter|screaming|applause|music|cheering|foreign)\]|\b(foreign speech|foreign|applause|laughter|screaming|speech)\b'
    noise_matches = re.findall(noise_pattern, text, flags=re.IGNORECASE)
    cleaned = re.sub(noise_pattern, '', text, flags=re.IGNORECASE)
    cleaned_words = [w for w in cleaned.split() if w.strip()]
    if len(cleaned_words) < 60:
        return False
    if len(noise_matches) >= 5 and (len(noise_matches) / len(words)) > 0.08:
        return False
    return True


def get_video_transcript(video_id: str, preferred_languages: list[str] | None = None, fallback_to_description: bool = True) -> str:
    api = YouTubeTranscriptApi()
    codes = list(preferred_languages or [])
    for c in COMMON_CODES:
        if c not in codes:
            codes.append(c)

    transcript = None
    try:
        transcript = api.fetch(video_id, languages=codes)
    except Exception:
        try:
            transcript_list = api.list(video_id)
            try:
                t_obj = transcript_list.find_transcript(codes)
                transcript = t_obj.fetch()
            except Exception:
                try:
                    t_obj = transcript_list.find_generated_transcript(codes)
                    transcript = t_obj.fetch()
                except Exception:
                    for t_obj in transcript_list:
                        try:
                            transcript = t_obj.fetch()
                            if transcript:
                                break
                        except Exception:
                            continue
        except Exception:
            pass

    if transcript:
        full_text = ' '.join(getattr(entry, 'text', entry.get('text', '') if isinstance(entry, dict) else str(entry)) for entry in transcript).strip()
        if is_transcript_usable(full_text):
            return full_text

    # If transcripts are unavailable/disabled on YouTube, attempt description fallback
    if fallback_to_description:
        desc_text = get_video_description_fallback(video_id)
        if desc_text and len(desc_text.strip()) >= 30:
            return desc_text.strip()

    raise NoTranscriptFound(video_id, codes, None)
