import json
import os
import platform
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def data_directory():
    override = os.environ.get("PVS_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if platform.system() == "Darwin":
        return Path.home() / "Library/Application Support/PersianVoiceStudio"
    if platform.system() == "Windows":
        return Path(os.environ["LOCALAPPDATA"]) / "PersianVoiceStudio"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "persian-voice-studio"


class Storage:
    def __init__(self, path):
        self.path = path
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in ("voices", "output", "models", "tmp"):
            (path / name).mkdir(mode=0o700, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS items (kind TEXT, id TEXT, body TEXT, PRIMARY KEY(kind,id))")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path / "studio.sqlite3")
        try:
            with db:
                yield db
        finally:
            db.close()

    def put(self, kind, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO items VALUES (?, ?, ?)", (kind, value["id"], json.dumps(value, ensure_ascii=False)))
        return value

    def list(self, kind):
        with self.connect() as db:
            rows = db.execute("SELECT body FROM items WHERE kind=? ORDER BY rowid DESC", (kind,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def latest(self, kind):
        with self.connect() as db:
            row = db.execute("SELECT body FROM items WHERE kind=? ORDER BY rowid DESC LIMIT 1", (kind,)).fetchone()
        return json.loads(row[0]) if row else None

    def get(self, kind, key):
        with self.connect() as db:
            row = db.execute("SELECT body FROM items WHERE kind=? AND id=?", (kind, key)).fetchone()
        return json.loads(row[0]) if row else None

    def delete(self, kind, key):
        with self.connect() as db:
            db.execute("DELETE FROM items WHERE kind=? AND id=?", (kind, key))
