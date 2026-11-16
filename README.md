# TubeInsight — YouTube-to-Knowledge Organizer

**Status (14 November 2026):** Working **local prototype** with a FastAPI backend, SQLite persistence, general-purpose AI content generator, API endpoints, and a browser interface. **Not production-ready, not yet a Flutter mobile app.** See [Remaining work](#remaining-work-and-limitations).

This README documents the implementation in the accompanying source archive and our earlier development lessons. Some earlier commands are included for historical learning purposes and are **not** required to run the current code. The model and provider calls have **not** been live-tested in this environment.

## What it does

1. Open the browser app at `http://127.0.0.1:8000/` or Swagger at `/docs`.
2. Create a folder such as `Cars`, `Recipes`, `Technology`, or `Travel`.
3. Paste a YouTube video URL, select a folder, choose an optional custom file name, output language, and content format.
4. TubeInsight checks the URL and requests the transcript (`youtube-transcript-api`).
5. Gemini converts the transcript into structured JSON. `auto` selects a relevant content format (e.g. recipe, tutorial, study notes, summary).
6. The backend validates the output structure and performs a basic script check, then saves it in SQLite.
7. Browse, search, rename, delete, share and retrieve the saved content using the browser or API.

If a transcript is disabled, unavailable, or blocked by YouTube, analysis cannot proceed. AI responses must be reviewed: formatting and language constraints do not guarantee accuracy.

## Technology stack

| Layer | Technology | Purpose |
|---|---|---|
| Server | Python 3.11+ and FastAPI | REST endpoints; Swagger/OpenAPI |
| Configuration and validation | Pydantic | Input and structured AI-output validation |
| YouTube text | youtube-transcript-api | Transcript lookup (subject to availability) |
| Generative AI | google-genai SDK, Gemini | Language conversion, summary, recipe/tutorial/notes generation |
| Persistence | SQLite (`sqlite3` built into Python) | Folders, files, JSON content, share tokens |
| Frontend (current) | HTML, CSS, browser JavaScript | Usable responsive local interface |
| Tooling | `uv` | Environment, dependencies, app execution |
| Tests | pytest + FastAPI TestClient | Offline API contract and database tests |
| Future mobile app | Flutter/Dart | Native mobile UI; **not in this archive** |
| Future cloud persistence | PostgreSQL + SQLAlchemy/Alembic | Multi-user scale and schema migrations; **not implemented** |

The `pyproject.toml` preserves the exact dependency constraints from the uploaded source; it does not yet declare `pytest`/`httpx` as dev dependencies. Add them as shown below.

## Start in five commands (macOS)

**Prerequisites:** Python 3.11+, `uv`, internet access for dependencies, and a Gemini API key from Google AI Studio. Shell examples assume you're inside `tubeinsight/` after extracting the archive.

```bash
cd tubeinsight
uv sync
export GEMINI_API_KEY='YOUR_PRIVATE_GEMINI_KEY'
uv run fastapi dev main.py
```

Open `http://127.0.0.1:8000/` for the new browser UI or `http://127.0.0.1:8000/docs` for Swagger. Stop the server with `Ctrl+C`. Running from the project directory is important for legacy learning scripts, which reference the DB by relative path.

The API only needs the key for `/analyze`; folder/file management works offline. Prefer supplying secrets through environment variables, not source files. Never paste your real key into a support chat or repository.

If you want an isolated database rather than `tubeinsight.db` in the source folder:

```bash
export TUBEINSIGHT_DB_PATH="$PWD/my_tubeinsight.db"
uv run fastapi dev main.py
```

The browser interface uses only same-origin HTTP. Do **not** expose the development server to the public internet.

### Keep your original data

The supplied archive intentionally **does not include** the original uploaded `tubeinsight.db`, `.venv`, `.git`, or private backup databases. **Keep your original project and existing DB on your Mac.** If replacing source files in your existing project, first back up the DB:

```bash
cp tubeinsight.db tubeinsight_before_upgrade.db
```

Copy the new Python, HTML, and README source files over the existing project but **do not overwrite or delete your original `tubeinsight.db`**. The current `database.initialize()` adds new columns to the old `files` table without deleting old rows. It cannot automatically repair all older/custom schemas. Test the upgrade using a backup copy first. The migrated copies of earlier files have their original JSON content, but `video_id`, source URL, and share token remain empty because the old schema didn't store those values.

### API health and documentation

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/folders
```

Expected health body: `{"status":"ok"}`.

## Architecture and data flow

```mermaid
flowchart TD
  A[Browser UI or future Flutter app] -->|POST /analyze| B[FastAPI / main.py]
  B --> C[Validate URL and folder]
  C --> D[YouTube transcript API]
  D --> E[Gemini via ai_service.py]
  E --> F[Pydantic structured output]
  F --> G[Script heuristic / language_validator.py]
  G -->|passes| H[SQLite / database.py]
  G -->|fails| I[HTTP 422, not saved]
  H --> J[Folder/file read APIs]
  J --> A
  H --> K[Optional public share token]
  K --> L[Public read-only /share/token]
```

**Request → persistence → response:** A user selects folder ID 1, sets a custom name (e.g. `Toyota Fortuner Review`), supplies a YouTube URL and chooses `summary`. FastAPI checks the folder, extracts the 11-character video ID, fetches a transcript, calls Gemini with the requested language and format, checks approximate script consistency, inserts structured JSON into `files.content`, and returns a new file ID. Future GET requests read the saved JSON without calling Gemini again.

**Important:** User file names and AI-generated titles are different. The database stores the user's choice in `files.title`; generated title is retained in the JSON `content.title`.

## Source tree

```text
tubeinsight/
├── main.py                   # FastAPI app, endpoints and HTTP validation
├── ai_service.py             # Gemini request, schemas, and response validation
├── database.py               # SQLite connection, schema creation and incremental upgrades
├── language_validator.py     # Simple writing-system heuristic
├── test_video_url.py         # URL parser helper, retained historical module name
├── test_transcript.py        # YouTube transcript helper, retained historical module name
├── web/index.html            # Responsive browser UI
├── tests/test_api.py         # Offline API tests
├── pyproject.toml            # Python project dependencies
├── uv.lock                   # Dependency lockfile from original project
├── .env.example              # Example environment variable names, no actual keys
├── .gitignore                # Excludes DB and credentials
├── recipe.json               # Historical demonstration recipe
├── test_*.py                 # Historical lesson/test scripts
├── save_recipe.py            # Historical one-off database script
├── get_recipes.py            # Historical read exercise
├── get_recipe_details.py     # Historical detail exercise
├── cleanup_folders.py       # Historical duplicate cleanup exercise
└── README.md
```

**Note:** Historical scripts are preserved for learning but aren't part of the live backend, and several insert rows when run. Avoid re-running them on valuable data.

## Database model

**folders**

| Field | Type | Details |
|---|---|---|
| id | INTEGER PRIMARY KEY | Folder ID |
| name | TEXT NOT NULL | Folder label; uniqueness enforced for a clean schema |

**files**

| Field | Type | Details |
|---|---|---|
| id | INTEGER PRIMARY KEY | File ID |
| title | TEXT | Custom save-as name |
| content | TEXT | Full AI data serialized as JSON |
| folder_id | INTEGER | References `folders.id` |
| video_id | TEXT | YouTube video ID, where available |
| source_url | TEXT | Canonical YouTube source URL |
| content_type | TEXT | `recipe`, `study_notes`, `tutorial`, `summary` |
| output_language | TEXT | User-requested output language |
| share_token | TEXT | Optional UUID-like public share token; NULL when not shared |
| created_at | TEXT | SQLite UTC creation timestamp for new files |

A folder can contain many files (one-to-many). File operations preserve the parent ID on move; deletion of a nonempty folder returns HTTP 409 rather than deleting its files. New files have no automatic duplicate detection yet.

SQLite enables foreign-key enforcement on connections in `database.py` and `/analyze` uses transactions. Schema upgrades currently use `PRAGMA table_info` plus `ALTER TABLE`, **not** Alembic.

## APIs

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Browser UI |
| GET | `/health` | Liveness check |
| GET | `/folders` | List folders |
| POST | `/folders` | Create folder (201 or duplicate 409) |
| PATCH | `/folders/{folder_id}` | Rename folder |
| DELETE | `/folders/{folder_id}` | Delete empty folder (204, or 409 if nonempty; pass `?force=true` to delete folder with files) |
| GET | `/folders/{folder_id}/files` | List folder files |
| GET | `/files?q=keyword` | Search file names |
| GET | `/files/{file_id}` | Read full structured JSON |
| POST | `/files` | Save structured content (201) |
| PATCH | `/files/{file_id}` | Rename, move, or update file content |
| DELETE | `/files/{file_id}` | Delete file (204) |
| POST | `/files/{file_id}/translate` | Translate existing saved file into another language (in-place or as copy) |
| POST | `/transcribe/bodhan` | Transcribe YouTube video audio using Bodhan AI Indic-Transcribe |
| POST | `/ocr` | Extract text/markdown from images using Bodhan AI Indic-OCR |
| POST | `/ocr/video` | Scan and extract on-screen code, slides, and recipe cards from video frames via OCR |
| POST | `/analyze/ocr` | Perform OCR on image and generate structured notes/recipes with Gemini |
| POST | `/files/{file_id}/share` | Create/return public sharing token |
| DELETE | `/files/{file_id}/share` | Revoke public sharing token |
| GET | `/share/{token}` | Public read-only HTML view |
| POST | `/analyze` | Analyze video using Gemini, check for duplicates (200/201) |

### Multilingual Support & Audio Fallback

- **Bodhan AI Indic-Transcribe (Speech-to-Text):** When YouTube captions are disabled or unavailable ("Transcript unavailable for this video"), TubeInsight can transcribe native Indian audio using Bodhan AI's `indic-transcribe` model (`BODHAN_STT_API_KEY`).
  - **Indian Language Coverage:** Telugu, Tamil, Hindi, Kannada, Malayalam, Bengali, Marathi, Gujarati, Punjabi, Odia, etc.
  - **Automatic Chunking:** Chunks audio via ffmpeg to guarantee reliable, high-fidelity transcription.
- **Bodhan AI Indic-OCR (Document & Recipe OCR):** TubeInsight supports extracting text, recipe cards, and handwritten notes directly from images using Bodhan AI's `indic-ocr` model (`BODHAN_OCR_API_KEY`).
  - Users can upload images directly from the web UI to extract recipe notes and generate structured files.
- **Supported Regional Languages:** All 22 Eighth Schedule Indian languages (Hindi, Telugu, Tamil, Kannada, Malayalam, Bengali, Marathi, Gujarati, Punjabi, Odia, Assamese, Urdu, Sanskrit, Konkani, Nepali, Bodo, Dogri, Maithili, Manipuri, Santali, Kashmiri, Sindhi) plus English and major world languages.
- **Duplicate Detection & Comparison Modal:** When analyzing a video with the same URL or title in a destination folder, TubeInsight detects the duplicate and displays a side-by-side readable comparison window with three options:
  1. **Keep Both:** Saves the new version as an additional file.
  2. **Replace Old One:** Overwrites the existing file with the newly generated content.
  3. **Leave as it is (No changes):** Discards the new generation and keeps the existing file intact.
- **Post-Save Language Change & Translation:** Even after saving in any language, users can translate the saved file into their regional language at any time with the "🌐 Change Language" button. Users can either update the file in place or save it as a new copy.
- **Folder and File Management in UI:** Rename folders, delete folders (with confirmation for non-empty folders), and move files between folders via the move modal or quick-move icons.

### Example: general video summary with custom save-as name

```bash
curl -X POST http://127.0.0.1:8000/folders \
  -H 'Content-Type: application/json' \
  -d '{"name":"Cars"}'
```

Use returned folder ID in this request:

```bash
curl -X POST http://127.0.0.1:8000/analyze \
  -H 'Content-Type: application/json' \
  -d '{
    "url":"https://youtu.be/t5OYBRtw1JM",
    "folder_id":1,
    "file_name":"My video notes",
    "output_language":"English",
    "content_type":"auto"
  }'
```

Replace `folder_id` with the actual ID. The example URL points to the cooking video used in earlier lessons; `auto` may select a recipe. For a genuine car video, supply its actual URL instead. Request schema supports `content_type`: `auto`, `recipe`, `study_notes`, `tutorial`, `summary` and `output_language`: `English`, `Hindi`, `Telugu`.

### HTTP responses

- `200`: read/update succeeded
- `201`: created resource (POST)
- `204`: delete succeeded, no body
- `400`: invalid YouTube URL
- `404`: folder, file or token not found
- `409`: duplicate folder or attempted deletion of nonempty folder
- `422`: invalid input, transcript unavailable, or detected output-script mismatch
- `502`: external transcript or AI provider failed
- `503`: missing Gemini key

## Commands from the learning journey

Commands below document earlier work, not all required to run the current code:

```bash
uv init tubeinsight                    # initial project scaffolding
cd tubeinsight                         # run from project root
uv add 'fastapi[standard]'             # FastAPI / Uvicorn
uv add youtube-transcript-api          # YouTube transcript client
uv add google-genai                    # Gemini SDK
uv run fastapi dev main.py             # local development server
uv run python test_video_url.py        # URL parser lesson
uv run python test_transcript.py       # transcript function lesson
uv run python test_ai.py               # first AI experiment
uv run python test_recipe_json.py      # structured JSON lesson
uv run python test_database.py         # SQLite schema lesson
uv run python save_recipe.py           # historical single-recipe insert
uv run python get_recipes.py           # historical folder query
uv run python get_recipe_details.py    # historical full JSON read
uv run python test_ai_service.py       # reusable AI service experiment
uv run python test_language_validator.py
uv run python test_field_language.py
uv run python test_recipe_validation.py
uv run python cleanup_folders.py      # historical duplicate cleanup; NOT routinely required
micro main.py                          # terminal editor used in lessons
ls                                     # inspect working directory
cp tubeinsight.db tubeinsight_backup.db # backup before schema changes
```

**Offline tests** (after creating/updating your local `uv` environment):

```bash
uv add --dev pytest httpx
uv run pytest -q tests/test_api.py
```

Tests use a temporary SQLite database and mock both external providers, so they don't call YouTube/Gemini or incur AI charges. The tests prove local endpoint behavior, not live AI success.

## Problems encountered and how we solved them

| Issue | Cause | Fix / lesson |
|---|---|---|
| `uv add` failed outside project directory | `pyproject.toml` wasn't in the current working directory | `cd tubeinsight` before adding packages |
| YouTube transcript `NoTranscriptFound` | Requested English while video offered auto-generated Telugu | Fetch supported source languages (`te`, `en`, later `hi`) |
| Gemini 503/high demand | Provider/model capacity issue | Retried and selected an available lighter model; model configurable by `GEMINI_MODEL` |
| Python `return` prevented Gemini/SQLite from running | Early return in `/analyze` | Single final return after all operations |
| `transcript` undefined | Retrieved data assigned to `full_transcript` | Use consistent variable names |
| SQLite `Incorrect number of bindings supplied` | One SQL `?`, but two parameters, or incorrect one-element tuple | Use `(1,)` for a one-element tuple |
| Duplicate `My Recipes` and `Study Notes` folders | Old setup script inserted repeatedly | Migrated referenced files, removed duplicate rows in historical cleanup script, created unique index |
| `CREATE TABLE IF NOT EXISTS` did not add UNIQUE | It does not modify existing tables | Added a unique index after cleanup; prototype migration checks for duplicates |
| Hindi request produced Telugu output | Gemini copied the source language | Added explicit system instructions and output-language request |
| Mostly Hindi response had Telugu title | Whole-response script count was dominated by Hindi | Validate title and other fields, not just aggregate text |
| Script detector can reject numbers-only strings | Nonletters produce `Unknown` | Current validator tolerates `Unknown` for recipe-level checks; still only heuristic |
| Browser `GET /analyze` returned 405 | Endpoint defined only for POST | Use Swagger POST or a POST HTTP client |
| `/health` returned 404 | Endpoint hadn't existed | Added `GET /health` |
| **Uploaded `main.py` did not parse** | Indentation error near recipe processing | Replaced with consistent clean endpoint module |
| **Uploaded `ai_service.py` did not parse** | Extra closing `)` after Gemini config | Rewrote the AI service to valid Python |
| URL parser printed output when imported | Test code ran at import time | Moved demo under `if __name__ == '__main__'` |
| Uploaded zip was about 28 MB with `.venv`, `.git`, databases, macOS resource forks | Whole working directory was compressed | Final delivery excludes environments, VCS, databases, private backup files and macOS metadata |

## Verification performed for this revised archive

- Checked Python syntax in updated modules.
- Exercised 4 offline API tests with mocks: folder CRUD/uniqueness, file operations, sharing/revocation with HTML escaping, and simulated `/analyze` with custom file name.
- Opened a **copy** of the user's original SQLite database and exercised non-destructive column migration. The original had **9 files** and the migrated copy still had **9 files**.
- **Not tested here:** actual Gemini calls, live YouTube transcript availability, serving the UI in a real Safari/Chrome session, production networking, security under hostile traffic, or Flutter builds. Those require testing in their target environments.

## Security and privacy

**LOCAL PROTOTYPE ONLY. Do not deploy to the internet as-is.** There is **no login or user access control**. Anyone with access to this server could browse, rename, delete, and share all files. Public share links are intentionally read-only and revokeable, but they should be enabled for real users only after authentication and authorization are implemented.

- `GEMINI_API_KEY` remains server-side and is not returned to the browser.
- YouTube URL parsing restricts accepted hosts and IDs; the server fetches transcripts using the parsed video ID, not arbitrary URLs.
- SQL uses placeholders for values rather than string concatenation.
- Public-share HTML escapes user-controlled content before rendering.
- Keep `.env`, `.db`, `.venv`, and internal Git metadata private.
- **Still needed before production:** login, per-user ownership, route authorization, HTTPS, CORS restricted to actual client origins, rate limiting, concurrency/worker model, server error logging/monitoring, backups, retention and deletion policies, legal/privacy review, safe content handling, and deployment configuration.
- Be mindful of YouTube terms and rights when accessing or sharing transcript-based output; extraction may be blocked.

## Remaining work and limitations

The functioning local UI/backend is an **intermediate milestone**, not a flawless deployed product. Prioritized next phases:

1. **Stabilize AI:** test with real videos in different languages and categories; retry/backoff for transient failures; trustworthy source citations and quantity validation; transcript language fallbacks.
2. **Multiuser data protection:** login/authentication, user ownership in DB, authorization for all file/folder/share operations, audit trail and rate limiting.
3. **Persistent production storage:** PostgreSQL, SQLAlchemy, Alembic migrations and backups; ID and folder uniqueness constraints per user.
4. **Better content management:** share revoke control in UI, editable summaries, drag-and-drop organization.
5. **Flutter app:** implement and test Android/iOS app against the APIs; app secrets and authentication token storage.
6. **Deployment:** HTTPS hosted backend, database, monitoring, health checks, privacy settings, uptime/availability checks.
7. **Automation/testing:** more unit/integration/E2E tests, CI, accessibility, usability, performance and failure-mode testing.
8. **Release:** signed mobile builds and real-device testing, privacy policy, distribution approvals and final documentation updates.

No real-world software can be guaranteed to have zero defects. A production release is ready only after the safety, reliability and device criteria are independently verified.

## Troubleshooting and useful operations

```bash
# Did uv install the correct environment?
uv run python -c 'import fastapi; print(fastapi.__version__)'

# Is Gemini key defined? Shows only presence (not key value).
uv run python -c 'import os; print(bool(os.getenv("GEMINI_API_KEY")))'

# Verify app routes and no syntax error.
uv run python -m compileall -q main.py ai_service.py database.py language_validator.py

# Test locally.
uv run pytest -q tests/test_api.py
```

**Common runtime errors:**

- `503 GEMINI_API_KEY not configured`: set the environment variable in the same shell as the FastAPI process.
- `422 Transcript unavailable`: try another supported YouTube video with accessible subtitles.
- `502 AI generation failed`: retry later, confirm key quota/model, inspect server logs without leaking secrets.
- `422 Language mismatch`: the AI returned a different writing system; retry with another language or video. Script detection is an approximation, not translation verification.
- `409 Folder already exists`: rename the new folder or use the existing one.
- `409 Move or delete files`: delete or move contained files before deleting a folder.

## Next implementation target

The existing API and browser interface are the fastest way to demonstrate end-to-end TubeInsight now. Next we should add authentication and persistent user accounts, make the remaining file-management UI actions available, and build Flutter against the stabilized API. Update this README when those milestones are complete rather than describing unfinished features as done.
