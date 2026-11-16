"""TubeInsight local prototype API.

WARNING: No user authentication. Keep bound to 127.0.0.1 and do not publish
this API until authentication/authorization and production safeguards exist.
"""
import html
import json
import os
import sqlite3
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field, field_validator
from youtube_transcript_api import NoTranscriptFound, TranscriptsDisabled, VideoUnavailable

import logging

from ai_service import ContentType, OutputLanguage, generate_content, translate_content, generate_quiz
from database import connect, file_dict, initialize
from language_validator import validate_generated_language
from bodhan_service import (
    transcribe_youtube_with_bodhan,
    extract_text_from_image,
    extract_text_from_video_frames,
    get_bodhan_stt_key,
    get_bodhan_ocr_key,
)
from test_transcript import get_video_transcript, LANGUAGE_CODES
from test_video_url import extract_video_id
from dotenv import load_dotenv

logger = logging.getLogger('tubeinsight')

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / '.env'
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=True)


def get_gemini_key() -> str | None:
    key = os.environ.get('GEMINI_API_KEY')
    if not key and ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
        key = os.environ.get('GEMINI_API_KEY')
    return key


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize()
    yield


app = FastAPI(title='TubeInsight API', version='0.2.0', lifespan=lifespan)


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator('name')
    @classmethod
    def normalize_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Folder name cannot be blank')
        return value


class FolderUpdate(FolderCreate):
    pass


class FileCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: dict
    folder_id: int = Field(gt=0)
    content_type: str = 'summary'
    output_language: str = 'English'
    video_id: str | None = None
    source_url: str | None = None

    @field_validator('title')
    @classmethod
    def normalize_title(cls, value):
        if not value.strip():
            raise ValueError('Title cannot be blank')
        return value.strip()


class FileUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    folder_id: int | None = Field(default=None, gt=0)
    content: dict | None = None
    content_type: str | None = None
    output_language: str | None = None
    video_id: str | None = None
    source_url: str | None = None

    @field_validator('title')
    @classmethod
    def normalize_title(cls, value):
        if value is not None and not value.strip():
            raise ValueError('Title cannot be blank')
        return value.strip() if value is not None else None


class VideoRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    folder_id: int = Field(gt=0)
    output_language: OutputLanguage = 'English'
    content_type: ContentType = 'auto'
    file_name: str | None = Field(default=None, max_length=200)
    duplicate_action: Literal['check', 'keep_both', 'replace', 'leave'] = 'check'
    replace_file_id: int | None = None
    transcript_text: str | None = None
    use_bodhan: bool = False
    bodhan_api_key: str | None = None
    use_video_ocr: bool = False


class VideoOCRRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    max_frames: int = Field(default=5, ge=1, le=10)
    bodhan_api_key: str | None = None


class BodhanTranscribeRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    language: str = 'Telugu'
    bodhan_api_key: str | None = None


class OCRRequest(BaseModel):
    image_base64: str = Field(min_length=1)
    mime_type: str = 'image/png'
    prompt: str | None = None
    bodhan_api_key: str | None = None


class AnalyzeOCRRequest(BaseModel):
    image_base64: str = Field(min_length=1)
    mime_type: str = 'image/png'
    folder_id: int = Field(gt=0)
    output_language: OutputLanguage = 'English'
    content_type: ContentType = 'auto'
    file_name: str | None = Field(default=None, max_length=200)
    duplicate_action: Literal['check', 'keep_both', 'replace', 'leave'] = 'check'
    replace_file_id: int | None = None
    bodhan_api_key: str | None = None




class TranslateRequest(BaseModel):
    target_language: OutputLanguage
    save_as_copy: bool = False
    new_title: str | None = Field(default=None, max_length=200)



@app.get('/')
def home():
    return FileResponse(
        ROOT / 'web' / 'index.html',
        headers={
            'Cache-Control': 'no-cache, no-store, must-revalidate',
            'Pragma': 'no-cache',
            'Expires': '0',
        }
    )


@app.get('/health')
def health():
    return {'status': 'ok'}


def require_folder(db, folder_id):
    row = db.execute('SELECT id, name FROM folders WHERE id = ?', (folder_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Folder not found')
    return row


def require_file(db, file_id):
    row = db.execute('SELECT * FROM files WHERE id = ?', (file_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='File not found')
    return row


@app.get('/folders')
def get_folders():
    with connect() as db:
        return [dict(r) for r in db.execute('SELECT id, name FROM folders ORDER BY id')]


@app.post('/folders', status_code=201)
def create_folder(folder: FolderCreate):
    with connect() as db:
        try:
            cursor = db.execute('INSERT INTO folders (name) VALUES (?)', (folder.name,))
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail='Folder already exists')
        return {'id': cursor.lastrowid, 'name': folder.name}


@app.patch('/folders/{folder_id}')
def rename_folder(folder_id: int, folder: FolderUpdate):
    with connect() as db:
        require_folder(db, folder_id)
        try:
            db.execute('UPDATE folders SET name = ? WHERE id = ?', (folder.name, folder_id))
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail='Folder already exists')
        return {'id': folder_id, 'name': folder.name}


@app.delete('/folders/{folder_id}', status_code=204)
def delete_folder(folder_id: int, force: bool = False):
    with connect() as db:
        require_folder(db, folder_id)
        count = db.execute('SELECT COUNT(*) FROM files WHERE folder_id = ?', (folder_id,)).fetchone()[0]
        if count and not force:
            raise HTTPException(status_code=409, detail=f'Folder contains {count} file(s). Move or delete files before deleting this folder, or confirm deleting folder with all files.')
        if count and force:
            db.execute('DELETE FROM files WHERE folder_id = ?', (folder_id,))
        db.execute('DELETE FROM folders WHERE id = ?', (folder_id,))
    return Response(status_code=204)


@app.get('/folders/{folder_id}/files')
def get_folder_files(folder_id: int):
    with connect() as db:
        require_folder(db, folder_id)
        return [file_dict(r) for r in db.execute('''
          SELECT id, title, folder_id, video_id, source_url, content_type,
                 output_language, created_at FROM files WHERE folder_id = ? ORDER BY id DESC
        ''', (folder_id,))]


@app.get('/files')
def search_files(q: str = '', folder_id: int | None = None):
    clauses, args = [], []
    if q.strip():
        clauses.append('title LIKE ? ESCAPE "\\"')
        escaped = q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        args.append('%' + escaped + '%')
    if folder_id is not None:
        clauses.append('folder_id = ?')
        args.append(folder_id)
    where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
    with connect() as db:
        return [file_dict(r) for r in db.execute('''SELECT id, title, folder_id,
            video_id, source_url, content_type, output_language, created_at
            FROM files''' + where + ' ORDER BY id DESC LIMIT 200', args)]


@app.get('/files/{file_id}')
def get_file_details(file_id: int):
    with connect() as db:
        return file_dict(require_file(db, file_id), include_content=True)


@app.post('/files', status_code=201)
def create_file(file: FileCreate):
    with connect() as db:
        require_folder(db, file.folder_id)
        cursor = db.execute('''INSERT INTO files
            (title, content, folder_id, content_type, output_language, video_id, source_url, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))''',
            (file.title, json.dumps(file.content, ensure_ascii=False), file.folder_id,
             file.content_type, file.output_language, file.video_id, file.source_url))
        return {'id': cursor.lastrowid, 'title': file.title,
                'folder_id': file.folder_id, 'message': 'File saved successfully'}


@app.patch('/files/{file_id}')
def update_file(file_id: int, update: FileUpdate):
    with connect() as db:
        current = require_file(db, file_id)
        if update.folder_id is not None:
            require_folder(db, update.folder_id)
        title = update.title if update.title is not None else current['title']
        folder_id = update.folder_id if update.folder_id is not None else current['folder_id']
        content = json.dumps(update.content, ensure_ascii=False) if update.content is not None else current['content']
        content_type = update.content_type if update.content_type is not None else current['content_type']
        output_language = update.output_language if update.output_language is not None else current['output_language']
        video_id = update.video_id if update.video_id is not None else current['video_id']
        source_url = update.source_url if update.source_url is not None else current['source_url']
        db.execute('''UPDATE files SET title = ?, folder_id = ?, content = ?,
                      content_type = ?, output_language = ?, video_id = ?, source_url = ?
                      WHERE id = ?''',
                   (title, folder_id, content, content_type, output_language, video_id, source_url, file_id))
        return {'id': file_id, 'title': title, 'folder_id': folder_id}


@app.delete('/files/{file_id}', status_code=204)
def delete_file(file_id: int):
    with connect() as db:
        require_file(db, file_id)
        db.execute('DELETE FROM files WHERE id = ?', (file_id,))
    return Response(status_code=204)


@app.post('/files/{file_id}/share')
def create_share(file_id: int):
    with connect() as db:
        row = require_file(db, file_id)
        token = row['share_token'] or uuid.uuid4().hex
        db.execute('UPDATE files SET share_token = ? WHERE id = ?', (token, file_id))
        return {'token': token, 'path': f'/share/{token}'}


@app.delete('/files/{file_id}/share', status_code=204)
def revoke_share(file_id: int):
    with connect() as db:
        require_file(db, file_id)
        db.execute('UPDATE files SET share_token = NULL WHERE id = ?', (file_id,))
    return Response(status_code=204)


@app.post('/files/{file_id}/translate')
def translate_file(file_id: int, req: TranslateRequest):
    if not get_gemini_key():
        raise HTTPException(status_code=503, detail='GEMINI_API_KEY not configured')

    with connect() as db:
        row = require_file(db, file_id)

    try:
        current_content = json.loads(row['content'])
    except Exception:
        raise HTTPException(status_code=422, detail='Invalid file content structure')

    content_type = row['content_type'] or 'auto'

    try:
        translated = translate_content(current_content, req.target_language, content_type)
    except Exception as e:
        err_str = str(e)
        if any(w in err_str for w in ('503', 'UNAVAILABLE', 'high demand', 'overloaded')):
            raise HTTPException(
                status_code=503,
                detail="Gemini AI is currently experiencing high demand. Automatic retries were attempted. Please try again in a few moments."
            )
        raise HTTPException(status_code=502, detail=f'Translation failed: {err_str}')

    check = validate_generated_language(translated, req.target_language)
    if not check['valid']:
        raise HTTPException(
            status_code=422,
            detail=f"Language mismatch in {check['field']}: expected {check['expected']}, detected {check['detected']}"
        )

    new_title = (req.new_title or '').strip() or translated.title

    with connect() as db:
        require_file(db, file_id)

        if req.save_as_copy:
            cursor = db.execute('''INSERT INTO files
                (title, content, folder_id, video_id, source_url, content_type, output_language, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))''',
                (new_title, translated.model_dump_json(), row['folder_id'],
                 row['video_id'], row['source_url'], translated.content_type,
                 req.target_language))
            new_file_id = cursor.lastrowid
            return {
                'message': f'Translated and saved as new copy in {req.target_language}',
                'file_id': new_file_id,
                'title': new_title,
                'folder_id': row['folder_id'],
                'output_language': req.target_language,
                'content': translated.model_dump(),
                'saved_as_copy': True
            }
        else:
            db.execute('''UPDATE files SET
                title = ?, content = ?, content_type = ?, output_language = ?
                WHERE id = ?''',
                (new_title, translated.model_dump_json(), translated.content_type,
                 req.target_language, file_id))
            return {
                'message': f'Language successfully changed to {req.target_language}',
                'file_id': file_id,
                'title': new_title,
                'folder_id': row['folder_id'],
                'output_language': req.target_language,
                'content': translated.model_dump(),
                'saved_as_copy': False
            }


@app.post('/files/{file_id}/quiz')
def get_file_quiz(file_id: int):
    with connect() as db:
        row = db.execute('SELECT * FROM files WHERE id = ?', (file_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='File not found')
    content = json.loads(row['content'])
    content_type = row['content_type'] or (content.get('content_type') if isinstance(content, dict) else None)
    if content_type != 'study_notes':
        raise HTTPException(
            status_code=400,
            detail="Practice quiz is only available for Study Notes."
        )
    output_language = row['output_language'] or 'English'
    try:
        quiz = generate_quiz(content, language=output_language)
        return {
            'status': 'ok',
            'file_id': file_id,
            'quiz': quiz.model_dump()
        }
    except Exception as e:
        err_str = str(e)
        if any(w in err_str for w in ('503', 'UNAVAILABLE', 'high demand', 'overloaded')):
            raise HTTPException(
                status_code=503,
                detail="Gemini AI is currently experiencing high demand. Please try again in a few moments."
            )
        raise HTTPException(status_code=502, detail=f"Failed to generate quiz: {err_str}")



@app.get('/share/{token}', response_class=HTMLResponse)
def public_share(token: str):
    if len(token) != 32 or not all(ch in '0123456789abcdef' for ch in token):
        raise HTTPException(status_code=404, detail='Shared file not found')
    with connect() as db:
        row = db.execute('SELECT title, content FROM files WHERE share_token = ?', (token,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Shared file not found')
    title = html.escape(row['title'])
    content = html.escape(json.dumps(json.loads(row['content']), ensure_ascii=False, indent=2))
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} | TubeInsight</title><style>body{{font:16px system-ui;max-width:850px;margin:3em auto;padding:0 1em;line-height:1.6}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f5f5;padding:1.5em;border-radius:12px}}</style><h1>{title}</h1><pre>{content}</pre><p>Shared using TubeInsight</p></html>'''


@app.post('/transcribe/bodhan')
def transcribe_with_bodhan_api(req: BodhanTranscribeRequest):
    try:
        text = transcribe_youtube_with_bodhan(req.url, req.language, req.bodhan_api_key)
        return {'status': 'ok', 'transcript': text}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Bodhan AI transcription failed: {str(e)}")


@app.post('/ocr')
def extract_ocr_text(req: OCRRequest):
    raw_b64 = req.image_base64
    mime = req.mime_type
    if ',' in raw_b64 and 'data:' in raw_b64:
        header, raw_b64 = raw_b64.split(',', 1)
        if 'image/' in header:
            mime = header.split(';')[0].replace('data:', '')
    try:
        import base64
        img_bytes = base64.b64decode(raw_b64)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid base64 image data: {str(e)}")

    server_key = get_bodhan_ocr_key(req.bodhan_api_key)
    try:
        text = extract_text_from_image(img_bytes, mime_type=mime, api_key=server_key, prompt=req.prompt)
        return {'status': 'ok', 'extracted_text': text}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"OCR failed: {str(e)}")


@app.post('/ocr/video')
def extract_video_ocr_api(req: VideoOCRRequest):
    try:
        text = extract_text_from_video_frames(req.url, max_frames=req.max_frames, api_key=req.bodhan_api_key)
        return {'status': 'ok', 'extracted_text': text}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Video OCR failed: {str(e)}")


@app.post('/analyze/ocr', status_code=201)
def analyze_ocr(req: AnalyzeOCRRequest, response: Response):
    with connect() as db:
        require_folder(db, req.folder_id)

    raw_b64 = req.image_base64
    mime = req.mime_type
    if ',' in raw_b64 and 'data:' in raw_b64:
        header, raw_b64 = raw_b64.split(',', 1)
        if 'image/' in header:
            mime = header.split(';')[0].replace('data:', '')
    try:
        import base64
        img_bytes = base64.b64decode(raw_b64)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid base64 image data: {str(e)}")

    server_key = get_bodhan_ocr_key(req.bodhan_api_key)
    if not server_key:
        raise HTTPException(
            status_code=503,
            detail="Bodhan AI OCR is not configured on the backend server. Please configure BODHAN_OCR_API_KEY in the server environment."
        )
    try:
        extracted_text = extract_text_from_image(img_bytes, mime_type=mime, api_key=server_key)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Bodhan AI OCR failed: {str(e)}")

    if not extracted_text or not extracted_text.strip():
        raise HTTPException(status_code=422, detail="No readable text or content could be extracted from this image.")

    if not get_gemini_key():
        raise HTTPException(status_code=503, detail='GEMINI_API_KEY not configured')

    try:
        result = generate_content(extracted_text, req.output_language, req.content_type)
    except Exception as e:
        err_str = str(e)
        if any(w in err_str for w in ('503', 'UNAVAILABLE', 'high demand', 'overloaded')):
            raise HTTPException(
                status_code=503,
                detail="Gemini AI is currently experiencing high demand. Automatic retries were attempted. Please try again in a few moments."
            )
        raise HTTPException(status_code=502, detail=f'AI generation failed: {err_str}')

    title = (req.file_name or '').strip() or result.title

    with connect() as db:
        require_folder(db, req.folder_id)

        existing = db.execute('''
            SELECT * FROM files WHERE folder_id = ? AND title = ?
            ORDER BY id DESC LIMIT 1
        ''', (req.folder_id, title)).fetchone()

        if existing is not None and req.duplicate_action == 'check':
            response.status_code = 200
            return {
                'status': 'duplicate_found',
                'message': 'A file with this name already exists in this folder.',
                'transcription_source': 'bodhan_ocr',
                'existing_file': file_dict(existing, include_content=True),
                'new_file': {
                    'title': title,
                    'folder_id': req.folder_id,
                    'video_id': None,
                    'source_url': 'image_ocr',
                    'content_type': result.content_type,
                    'output_language': req.output_language,
                    'content': result.model_dump()
                }
            }

        if existing is not None and req.duplicate_action == 'replace':
            target_id = req.replace_file_id or existing['id']
            db.execute('''UPDATE files SET
               title = ?, content = ?, folder_id = ?, source_url = ?,
               content_type = ?, output_language = ?
               WHERE id = ?''',
               (title, result.model_dump_json(), req.folder_id,
                'image_ocr', result.content_type,
                req.output_language, target_id))
            response.status_code = 200
            return {
                'status': 'replaced',
                'message': 'File replaced successfully',
                'file_id': target_id,
                'file_name': title,
                'folder_id': req.folder_id,
                'content_type': result.content_type,
                'output_language': req.output_language,
                'transcription_source': 'bodhan_ocr',
                'content': result.model_dump()
            }

        if existing is not None and req.duplicate_action == 'leave':
            response.status_code = 200
            return {
                'status': 'left_as_is',
                'message': 'No changes made. Kept existing file.',
                'file_id': existing['id'],
                'file_name': existing['title'],
                'folder_id': req.folder_id,
                'content_type': existing['content_type'],
                'output_language': existing['output_language'],
                'transcription_source': 'bodhan_ocr',
                'content': json.loads(existing['content'])
            }

        cursor = db.execute('''INSERT INTO files
           (title, content, folder_id, video_id, source_url, content_type, output_language, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))''',
           (title, result.model_dump_json(), req.folder_id, None,
            'image_ocr', result.content_type, req.output_language))
        file_id = cursor.lastrowid
        db.commit()

    return {
        'status': 'created',
        'message': 'Notes generated successfully from image OCR',
        'file_id': file_id,
        'file_name': title,
        'folder_id': req.folder_id,
        'content_type': result.content_type,
        'output_language': req.output_language,
        'transcription_source': 'bodhan_ocr',
        'extracted_ocr_text': extracted_text,
        'content': result.model_dump()
    }


@app.post('/analyze', status_code=201)
def analyze_video(video: VideoRequest, response: Response):
    video_id = extract_video_id(video.url)
    if video_id is None:
        raise HTTPException(status_code=400, detail='Invalid YouTube URL')
    with connect() as db:
        require_folder(db, video.folder_id)

    transcript = None
    transcription_source = 'youtube_captions'

    # Case 1: Custom transcript or notes provided manually
    if video.transcript_text and video.transcript_text.strip():
        transcript = video.transcript_text.strip()
        transcription_source = 'custom_notes'

    # Case 2: User explicitly selected Bodhan AI speech-to-text
    elif video.use_bodhan:
        server_key = get_bodhan_stt_key(video.bodhan_api_key)
        if not server_key:
            raise HTTPException(
                status_code=503,
                detail="Bodhan AI Speech-to-Text is not configured on the backend server. Please configure BODHAN_STT_API_KEY in the server environment."
            )
        try:
            transcript = transcribe_youtube_with_bodhan(
                video.url,
                language=video.output_language,
                api_key=server_key
            )
            if transcript:
                transcription_source = 'bodhan_ai'
        except Exception as se:
            raise HTTPException(status_code=502, detail=f"Bodhan AI speech-to-text failed: {str(se)}")

    # Case 3: Default flow - Fetch native YouTube captions
    else:
        preferred = []
        lang_code = LANGUAGE_CODES.get(video.output_language)
        if lang_code:
            preferred.append(lang_code)
        if 'en' not in preferred:
            preferred.append('en')

        try:
            transcript = get_video_transcript(video_id, preferred_languages=preferred, fallback_to_description=False)
            if transcript:
                transcription_source = 'youtube_captions'
        except TypeError:
            try:
                transcript = get_video_transcript(video_id)
                if transcript:
                    transcription_source = 'youtube_captions'
            except Exception:
                transcript = None
        except Exception:
            transcript = None

        # If native YouTube captions are missing or unusable, and Bodhan AI is configured on server:
        # Seamlessly use backend Bodhan AI speech-to-text!
        if not transcript and get_bodhan_stt_key():
            try:
                logger.info("YouTube captions missing/unusable for %s; using backend Bodhan AI", video_id)
                transcript = transcribe_youtube_with_bodhan(
                    video.url,
                    language=video.output_language,
                    api_key=get_bodhan_stt_key()
                )
                if transcript:
                    transcription_source = 'bodhan_ai'
            except Exception as se:
                logger.warning("Bodhan AI fallback failed for %s: %s", video_id, se)
                transcript = None

        # If transcript is still missing, attempt description fallback
        if not transcript:
            from test_transcript import get_video_description_fallback
            desc_text = get_video_description_fallback(video_id)
            if desc_text and len(desc_text.strip()) >= 30:
                transcript = desc_text.strip()
                transcription_source = 'video_description'

    # Extract on-screen visual text & code from video frames via OCR if requested
    video_ocr_text = None
    if video.use_video_ocr:
        try:
            logger.info("Scanning video frames with OCR for %s", video_id)
            video_ocr_text = extract_text_from_video_frames(video.url, max_frames=5, api_key=video.bodhan_api_key)
        except Exception as ve:
            logger.warning("Video OCR frame scanning failed for %s: %s", video_id, ve)

    # If audio transcript is missing, but video frame OCR found text (e.g. silent coding or slide video):
    if not transcript and video_ocr_text and video_ocr_text.strip():
        transcript = video_ocr_text.strip()
        transcription_source = 'video_frame_ocr'

    if not transcript:
        raise HTTPException(
            status_code=422,
            detail=(
                'Transcript unavailable for this video. YouTube captions are not enabled for this video. '
                'You can transcribe it with Bodhan AI or paste notes manually.'
            )
        )

    # Combine spoken audio transcript with on-screen visual frame OCR text
    final_content_input = transcript
    if video_ocr_text and video_ocr_text.strip() and transcription_source != 'video_frame_ocr':
        final_content_input = (
            f"SPOKEN AUDIO TRANSCRIPT:\n{transcript}\n\n"
            f"=== ON-SCREEN VISUAL TEXT & CODE (EXTRACTED VIA VIDEO FRAME OCR) ===\n"
            f"{video_ocr_text.strip()}"
        )
        if transcription_source == 'youtube_captions':
            transcription_source = 'youtube_captions_plus_ocr'
        elif transcription_source == 'bodhan_ai':
            transcription_source = 'bodhan_ai_plus_ocr'
        elif transcription_source == 'custom_notes':
            transcription_source = 'custom_notes_plus_ocr'

    if not get_gemini_key():
        raise HTTPException(status_code=503, detail='GEMINI_API_KEY not configured')
    try:
        result = generate_content(final_content_input, video.output_language, video.content_type)
    except Exception as e:
        err_str = str(e)
        if any(w in err_str for w in ('503', 'UNAVAILABLE', 'high demand', 'overloaded')):
            raise HTTPException(
                status_code=503,
                detail="Gemini AI is currently experiencing high demand. Automatic retries were attempted. Please try again in a few moments."
            )
        raise HTTPException(status_code=502, detail=f'AI generation failed: {err_str}')
    check = validate_generated_language(result, video.output_language)
    if not check['valid']:
        logger.warning(
            "Language validator notice: field %s detected %s (expected %s)",
            check.get('field'), check.get('detected'), check.get('expected')
        )
    title = (video.file_name or '').strip() or result.title

    with connect() as db:
        require_folder(db, video.folder_id)

        # Check for duplicate in this folder
        existing = db.execute('''
            SELECT * FROM files WHERE folder_id = ? AND video_id = ?
            ORDER BY id DESC LIMIT 1
        ''', (video.folder_id, video_id)).fetchone()
        if not existing and title:
            existing = db.execute('''
                SELECT * FROM files WHERE folder_id = ? AND title = ?
                ORDER BY id DESC LIMIT 1
            ''', (video.folder_id, title)).fetchone()

        # If duplicate detected and user hasn't chosen keep_both / replace / leave
        if existing is not None and video.duplicate_action == 'check':
            response.status_code = 200
            return {
                'status': 'duplicate_found',
                'message': 'A file with this video or name already exists in this folder.',
                'transcription_source': transcription_source,
                'existing_file': file_dict(existing, include_content=True),
                'new_file': {
                    'title': title,
                    'folder_id': video.folder_id,
                    'video_id': video_id,
                    'source_url': f'https://www.youtube.com/watch?v={video_id}',
                    'content_type': result.content_type,
                    'output_language': video.output_language,
                    'content': result.model_dump()
                }
            }

        # User chose: Replace old one
        if existing is not None and video.duplicate_action == 'replace':
            target_id = video.replace_file_id or existing['id']
            db.execute('''UPDATE files SET
               title = ?, content = ?, folder_id = ?, video_id = ?, source_url = ?,
               content_type = ?, output_language = ?
               WHERE id = ?''',
               (title, result.model_dump_json(), video.folder_id, video_id,
                f'https://www.youtube.com/watch?v={video_id}', result.content_type,
                video.output_language, target_id))
            response.status_code = 200
            return {
                'status': 'replaced',
                'message': 'File replaced successfully',
                'file_id': target_id,
                'file_name': title,
                'folder_id': video.folder_id,
                'video_id': video_id,
                'content_type': result.content_type,
                'output_language': video.output_language,
                'transcription_source': transcription_source,
                'content': result.model_dump()
            }

        # User chose: Leave as it is
        if existing is not None and video.duplicate_action == 'leave':
            response.status_code = 200
            return {
                'status': 'left_as_is',
                'message': 'No changes made. Kept existing file.',
                'file_id': existing['id'],
                'file_name': existing['title'],
                'folder_id': video.folder_id,
                'video_id': existing['video_id'],
                'content_type': existing['content_type'],
                'output_language': existing['output_language'],
                'transcription_source': transcription_source,
                'content': json.loads(existing['content'])
            }

        # User chose: Keep both OR brand new file
        cursor = db.execute('''INSERT INTO files
           (title, content, folder_id, video_id, source_url, content_type, output_language, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))''',
           (title, result.model_dump_json(), video.folder_id, video_id,
            f'https://www.youtube.com/watch?v={video_id}', result.content_type,
            video.output_language))
        file_id = cursor.lastrowid

    return {
        'status': 'created',
        'message': 'Content generated and saved successfully',
        'file_id': file_id,
        'file_name': title,
        'folder_id': video.folder_id,
        'video_id': video_id,
        'content_type': result.content_type,
        'output_language': video.output_language,
        'transcription_source': transcription_source,
        'content': result.model_dump()
    }
