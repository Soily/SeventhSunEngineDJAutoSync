"""Engine DJ playlist title compatibility, independent of host filesystem names."""
from hashlib import sha256
import re


def normalize_playlist_name(name):
    # Engine DJ's Rename editor rejects semicolons. Preserve all other tested
    # characters, including whitespace, Unicode, commas and parentheses.
    return name.replace(';', ',')


def collision_name(name, attempt=0):
    """Stable alternative for a source title whose normalized name is occupied."""
    token = sha256(name.casefold().encode('utf-8')).hexdigest()[:12]
    suffix = f' [{token}]' if not attempt else f' [{token}-{attempt}]'
    return normalize_playlist_name(name) + suffix


def is_normalized_alias(title, source):
    if normalize_playlist_name(source) == source:
        return False
    stem = collision_name(source)
    return (title.casefold() == normalize_playlist_name(source).casefold()
            or title.casefold() == stem.casefold()
            or re.fullmatch(re.escape(stem[:-1]) + r'-[1-9][0-9]*\]', title, re.I) is not None)


def read_bindings(inventory, uuid, root):
    """Optional durable aliases in AutoSync's own inventory, never Engine DJ."""
    import json
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    with closing(sqlite3.connect(Path(inventory).absolute().as_uri()+'?mode=ro', uri=True, timeout=5)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='playlist_name_bindings'").fetchone():
            return {}
        return {tuple(json.loads(key)): (pid, title) for key,pid,title in db.execute(
            'SELECT source_key,playlist_id,title FROM playlist_name_bindings WHERE uuid=? AND root_id=?',
            (uuid.lower(),root))}


def remember_bindings(inventory, hierarchy):
    import json
    import sqlite3
    from contextlib import closing
    records = {k:v for k,v in hierarchy.alias_records.items() if hierarchy.bindings.get(k) != v}
    if not records:
        return
    with closing(sqlite3.connect(inventory, timeout=5)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS playlist_name_bindings (
            uuid TEXT NOT NULL, root_id INTEGER NOT NULL, source_key TEXT NOT NULL,
            playlist_id INTEGER NOT NULL, title TEXT NOT NULL,
            PRIMARY KEY(uuid,root_id,source_key))''')
        db.executemany('INSERT OR REPLACE INTO playlist_name_bindings VALUES (?,?,?,?,?)',
            [(hierarchy.primary.uuid.lower(),hierarchy.root,json.dumps(key,ensure_ascii=False),pid,title)
             for key,(pid,title) in records.items()])
