"""Database persistence for TubeInsight: Supports PostgreSQL (production) & SQLite (local/test)."""
import json
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger('tubeinsight.database')

DB_PATH = Path(os.environ.get('TUBEINSIGHT_DB_PATH', str(Path(__file__).resolve().parent / 'tubeinsight.db')))


def get_database_url() -> str | None:
    url = os.environ.get('DATABASE_URL')
    if url and url.strip():
        url = url.strip()
        # Render / Heroku compatibility: convert postgres:// to postgresql://
        if url.startswith('postgres://'):
            url = 'postgresql://' + url[len('postgres://'):]
        return url
    return None


class DatabaseIntegrityError(sqlite3.IntegrityError):
    """Raised when a unique constraint or foreign key constraint is violated."""
    pass


class Row(dict):
    """Dual-access row supporting both column name (mapping) and index (tuple) lookup."""
    def __init__(self, mapping, tuple_values):
        super().__init__(mapping)
        self._tuple = tuple(tuple_values)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._tuple[key]
        return super().__getitem__(key)


def postgres_row_factory(cursor):
    col_names = [col.name for col in cursor.description] if cursor.description else []
    def make_row(values):
        mapping = dict(zip(col_names, values))
        return Row(mapping, values)
    return make_row


class PostgresCursorWrapper:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def __iter__(self):
        return iter(self._cursor)


class PostgresConnectionWrapper:
    def __init__(self, conn):
        self._conn = conn

    def execute(self, query: str, params: tuple | list = ()):
        clean_query = query.replace('?', '%s')
        clean_query = re.sub(
            r"datetime\s*\(\s*'now'\s*\)",
            "TO_CHAR(NOW(), 'YYYY-MM-DD HH24:MI:SS')",
            clean_query,
            flags=re.IGNORECASE
        )
        is_insert = clean_query.strip().upper().startswith('INSERT INTO')
        has_returning = 'RETURNING' in clean_query.upper()

        if is_insert and not has_returning:
            clean_query = clean_query.rstrip().rstrip(';') + ' RETURNING id;'

        try:
            cursor = self._conn.execute(clean_query, params)
            lastrowid = None
            if is_insert:
                try:
                    row = cursor.fetchone()
                    if row is not None:
                        lastrowid = row['id'] if 'id' in row else row[0]
                except Exception:
                    pass
            return PostgresCursorWrapper(cursor, lastrowid=lastrowid)
        except Exception as e:
            err_str = str(e).lower()
            if any(term in err_str for term in ('unique', 'integrity', 'duplicate', 'violates unique')):
                raise DatabaseIntegrityError(str(e)) from e
            raise


@contextmanager
def connect():
    db_url = get_database_url()
    if db_url:
        import psycopg
        conn = psycopg.connect(db_url, row_factory=postgres_row_factory)
        wrapped = PostgresConnectionWrapper(conn)
        try:
            yield wrapped
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(DB_PATH, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def initialize():
    db_url = get_database_url()
    if db_url:
        with connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS folders (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL UNIQUE
            )''')
            db.execute('''CREATE TABLE IF NOT EXISTS files (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
                video_id TEXT,
                source_url TEXT,
                content_type TEXT NOT NULL DEFAULT 'recipe',
                output_language TEXT NOT NULL DEFAULT 'English',
                share_token TEXT,
                created_at TEXT NOT NULL DEFAULT ''
            )''')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_files_share_token ON files(share_token)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_files_folder_id ON files(folder_id)')
            logger.info("PostgreSQL database initialized successfully.")
    else:
        with connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            )''')
            db.execute('''CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                folder_id INTEGER NOT NULL REFERENCES folders(id)
            )''')
            existing = {row['name'] for row in db.execute('PRAGMA table_info(files)')}
            additions = {
                'video_id': 'TEXT',
                'source_url': 'TEXT',
                'content_type': "TEXT NOT NULL DEFAULT 'recipe'",
                'output_language': "TEXT NOT NULL DEFAULT 'English'",
                'share_token': 'TEXT',
                'created_at': "TEXT NOT NULL DEFAULT ''"
            }
            for column, definition in additions.items():
                if column not in existing:
                    db.execute(f'ALTER TABLE files ADD COLUMN {column} {definition}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_files_share_token ON files(share_token)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_files_folder_id ON files(folder_id)')
            names = db.execute('SELECT name FROM folders GROUP BY name HAVING COUNT(*) > 1').fetchall()
            if not names:
                db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_unique_name ON folders(name)')
            logger.info("SQLite database initialized successfully at %s.", DB_PATH)


def file_dict(row, include_content=False):
    data = dict(row)
    if include_content and 'content' in data:
        data['content'] = json.loads(data['content'])
    else:
        data.pop('content', None)
    data.pop('share_token', None)
    return data
