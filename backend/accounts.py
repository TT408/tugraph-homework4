"""Local accounts and per-user conversation history; no default credentials."""
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / 'logs/private/application.sqlite3'


@contextmanager
def connect():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATABASE, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
          salt TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, conversation TEXT NOT NULL,
          question TEXT NOT NULL, response TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS maintenance(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, action TEXT NOT NULL,
          payload TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL);
        ''')
        yield db
        db.commit()
    finally:
        db.close()


def create_user(username, password, role='user'):
    if not isinstance(username, str) or not 3 <= len(username.strip()) <= 40:
        raise ValueError('Username length must be 3–40')
    if not isinstance(password, str) or not 12 <= len(password) <= 200:
        raise ValueError('Password length must be 12–200')
    if role not in ('user', 'admin'):
        raise ValueError('Invalid role')
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    with connect() as db:
        db.execute('INSERT INTO users(username,salt,password_hash,role) VALUES(?,?,?,?)',
                   (username.strip(), salt, digest, role))


def login(username, password):
    with connect() as db:
        row = db.execute('SELECT * FROM users WHERE username=? AND enabled=1', (username,)).fetchone()
        if not row:
            return None
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(row['salt']), n=16384, r=8, p=1).hex()
        if not hmac.compare_digest(digest, row['password_hash']):
            return None
        token = secrets.token_urlsafe(32)
        db.execute('INSERT INTO sessions VALUES(?,?,?)',
                   (hashlib.sha256(token.encode()).hexdigest(), row['id'], time.time()+8*3600))
        return token


def identity(token):
    if not token:
        return None
    with connect() as db:
        row = db.execute('''SELECT u.id,u.username,u.role FROM sessions s JOIN users u ON u.id=s.user_id
          WHERE s.token_hash=? AND s.expires>? AND u.enabled=1''',
                         (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
        return dict(row) if row else None


def logout(token):
    with connect() as db:
        db.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),))


def history(user_id, conversation):
    with connect() as db:
        rows = db.execute('SELECT id,question,response,created FROM messages WHERE user_id=? AND conversation=? ORDER BY id DESC LIMIT 20',
                          (user_id, conversation)).fetchall()
        return [dict(row, response=json.loads(row['response'])) for row in reversed(rows)]


def remember(user_id, conversation, question, response):
    with connect() as db:
        db.execute('INSERT INTO messages(user_id,conversation,question,response,created) VALUES(?,?,?,?,?)',
                   (user_id, conversation, question, json.dumps(response, ensure_ascii=False), time.time()))
