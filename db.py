import os, json, sqlite3
from pathlib import Path
from contextlib import contextmanager

DB_PATH = os.getenv("DATABASE_PATH", "./data/wolf.sqlite3")
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()

def init_db():
    with conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS settings (
            guild_id TEXT NOT NULL, page_id TEXT NOT NULL,
            data_json TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(guild_id,page_id))""")
        c.execute("""CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, rating INTEGER NOT NULL,
            text TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("""CREATE TABLE IF NOT EXISTS bot_guilds (
            guild_id TEXT PRIMARY KEY, joined_at TEXT DEFAULT CURRENT_TIMESTAMP)""")

def get_all_settings(guild_id):
    with conn() as c:
        rows = c.execute("SELECT page_id,data_json FROM settings WHERE guild_id=?", (str(guild_id),)).fetchall()
    return {r["page_id"]: json.loads(r["data_json"]) for r in rows}

def get_setting(guild_id, page_id):
    with conn() as c:
        row = c.execute("SELECT data_json FROM settings WHERE guild_id=? AND page_id=?", (str(guild_id), page_id)).fetchone()
    return json.loads(row["data_json"]) if row else {}

def put_setting(guild_id, page_id, data):
    with conn() as c:
        c.execute("""INSERT INTO settings(guild_id,page_id,data_json,updated_at)
          VALUES(?,?,?,CURRENT_TIMESTAMP)
          ON CONFLICT(guild_id,page_id) DO UPDATE SET data_json=excluded.data_json,updated_at=CURRENT_TIMESTAMP""",
          (str(guild_id), page_id, json.dumps(data, ensure_ascii=False)))

def set_bot_guild(guild_id):
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO bot_guilds(guild_id) VALUES(?)", (str(guild_id),))

def remove_bot_guild(guild_id):
    with conn() as c:
        c.execute("DELETE FROM bot_guilds WHERE guild_id=?", (str(guild_id),))

def list_bot_guilds():
    with conn() as c:
        return [r["guild_id"] for r in c.execute("SELECT guild_id FROM bot_guilds").fetchall()]

def add_review(rating, text):
    with conn() as c:
        c.execute("INSERT INTO reviews(rating,text) VALUES(?,?)", (rating, text))
