"""Durable, host-local publishing and opt-in feedback."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from uuid import UUID

from page_tags import SLUG, ensure_tags

MAX_HTML = 4 * 1024 * 1024
THREAD_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}')


class Conflict(ValueError):
    pass


class Publications:
    def __init__(self, state):
        state = Path(state)
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = state / 'publications.sqlite3'
        fd = os.open(self.db, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS pages (
                    slug TEXT PRIMARY KEY, head INTEGER NOT NULL,
                    thread TEXT, review_key TEXT
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    slug TEXT NOT NULL REFERENCES pages(slug),
                    revision INTEGER NOT NULL, title TEXT NOT NULL, tags TEXT NOT NULL,
                    body TEXT NOT NULL, saved TEXT NOT NULL, restored_from INTEGER,
                    PRIMARY KEY (slug, revision)
                );
                CREATE TABLE IF NOT EXISTS feedback (
                    id TEXT PRIMARY KEY, slug TEXT NOT NULL, revision INTEGER NOT NULL,
                    anchor TEXT NOT NULL, body TEXT NOT NULL, saved TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    FOREIGN KEY (slug, revision) REFERENCES revisions(slug, revision)
                );
            """)

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.db)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        try:
            with db:
                if write:
                    db.execute('BEGIN IMMEDIATE')
                yield db
        finally:
            db.close()

    @staticmethod
    def save_revision(db, slug, revision, title, tags, body, restored_from=None):
        saved = datetime.now(timezone.utc).isoformat()
        db.execute('INSERT INTO revisions VALUES (?, ?, ?, ?, ?, ?, ?)',
                   (slug, revision, title, tags, body, saved, restored_from))
        db.execute('UPDATE pages SET head = ? WHERE slug = ?', (revision, slug))

    def publish(self, root, slug, title, tags, body, expect=None, thread=None):
        if not SLUG.fullmatch(slug):
            raise ValueError('Use a lowercase Page slug with letters, digits and hyphens')
        if title is not None and (not title.strip() or len(title) > 160):
            raise ValueError('Use a title of 1–160 characters')
        if not body.strip() or len(body.encode('utf-8')) > MAX_HTML:
            raise ValueError('Provide a nonempty UTF-8 HTML file no larger than 4 MiB')
        if thread is not None and not THREAD_ID.fullmatch(thread):
            raise ValueError('Feedback requires a valid T3CODE_THREAD_ID')
        if (Path(root) / 'src' / slug).exists() or (Path(root) / 'build' / (slug + '.html')).exists():
            raise Conflict('This slug belongs to a file-backed Page. Choose a different slug.')
        with self.connect(write=True) as db:
            page = db.execute('''
                SELECT p.*, r.title, r.tags FROM pages p
                JOIN revisions r ON p.slug = r.slug AND p.head = r.revision
                WHERE p.slug = ?
            ''', (slug,)).fetchone()
            if page is None:
                if expect is not None:
                    raise Conflict('This Page has no published revision')
                db.execute('INSERT INTO pages(slug, head) VALUES (?, 0)', (slug,))
            elif page['head'] != expect:
                raise Conflict(f"Current revision is {page['head']}. Review it and pass --expect {page['head']}.")
            if thread is not None:
                if page and page['thread'] and page['thread'] != thread:
                    raise Conflict('Feedback is already bound to a different publishing thread')
                if not page or page['thread'] is None:
                    db.execute('UPDATE pages SET thread = ?, review_key = ? WHERE slug = ?',
                               (thread, secrets.token_urlsafe(32), slug))
            title = title.strip() if title is not None else (page['title'] if page else slug.replace('-', ' ').capitalize())
            meta = {'title': title}
            if tags is not None:
                meta['tags'] = tags
            elif page:
                meta['tags'] = json.loads(page['tags'])
            normalized = json.dumps(ensure_tags(slug, meta)['tags'])
            revision = (expect or 0) + 1
            self.save_revision(db, slug, revision, title, normalized, body)
            return revision

    def restore(self, slug, revision, expect):
        with self.connect(write=True) as db:
            page = db.execute('SELECT head FROM pages WHERE slug = ?', (slug,)).fetchone()
            old = db.execute('SELECT * FROM revisions WHERE slug = ? AND revision = ?', (slug, revision)).fetchone()
            if old is None:
                raise ValueError('Revision not found')
            if page['head'] != expect:
                raise Conflict(f"Current revision is {page['head']}. Review it and pass --expect {page['head']}.")
            self.save_revision(db, slug, expect + 1, old['title'], old['tags'], old['body'], revision)
            return expect + 1

    def lookup(self, slug, revision=None):
        with self.connect() as db:
            return db.execute("""
                SELECT r.*, p.head FROM pages p
                JOIN revisions r ON p.slug = r.slug AND r.revision = COALESCE(?, p.head)
                WHERE p.slug = ?
            """, (revision, slug)).fetchone()

    def history(self, slug):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT revision, title, saved, restored_from FROM revisions
                WHERE slug = ? ORDER BY revision DESC
            """, (slug,))]

    def review_key(self, slug):
        with self.connect() as db:
            row = db.execute('SELECT review_key FROM pages WHERE slug = ?', (slug,)).fetchone()
            return row['review_key'] if row else None

    def catalog(self, query='', tags=()):
        with self.connect() as db:
            rows = db.execute("""
                SELECT r.slug, r.title, r.saved, r.tags FROM pages p
                JOIN revisions r ON p.slug = r.slug AND p.head = r.revision
            """).fetchall()
        words = re.findall(r'[a-z0-9]+', query.lower())
        pages = []
        for row in rows:
            current_tags = json.loads(row['tags'])
            haystack = ' '.join([row['slug'], row['title'], *current_tags]).lower().replace('-', ' ')
            if all(word in haystack for word in words) and set(tags).issubset(current_tags):
                pages.append({'id': row['slug'], 'title': row['title'], 'updatedAt': row['saved'],
                              'automatic': False, 'tags': current_tags, 'status': {'state': 'done'}})
        return pages

    def add_feedback(self, slug, key, data):
        expected_key = self.review_key(slug)
        if not expected_key or not key.isascii() or not hmac.compare_digest(key, expected_key):
            raise PermissionError('Open the review link to send feedback')
        comment_id, revision, anchor, body = (data.get(field) for field in ('id', 'revision', 'anchor', 'body'))
        if not isinstance(comment_id, str) or len(comment_id) != 36 or str(UUID(comment_id)) != comment_id:
            raise ValueError('Invalid comment ID')
        if type(revision) is not int or not 1 <= revision <= 2**63 - 1:
            raise ValueError('Invalid revision')
        if not isinstance(anchor, str) or len(anchor) > 300:
            raise ValueError('Use at most 300 characters to identify the section')
        if not isinstance(body, str) or not body.strip() or len(body) > 2000:
            raise ValueError('Enter a comment of 1–2000 characters')
        values = (slug, revision, anchor.strip(), body.strip())
        with self.connect(write=True) as db:
            old = db.execute('SELECT slug, revision, anchor, body, status FROM feedback WHERE id = ?',
                             (comment_id,)).fetchone()
            if old:
                if tuple(old)[:4] != values:
                    raise Conflict('This comment ID has already been used')
                return old['status']
            if not db.execute('SELECT 1 FROM revisions WHERE slug = ? AND revision = ?', (slug, revision)).fetchone():
                raise ValueError('Revision not found')
            db.execute('INSERT INTO feedback(id, slug, revision, anchor, body, saved) VALUES (?, ?, ?, ?, ?, ?)',
                       (comment_id, *values, datetime.now(timezone.utc).isoformat()))
            return 'queued'

    def feedback(self, slug):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM feedback WHERE slug = ? ORDER BY saved, id', (slug,))]

    def claim_feedback(self):
        with self.connect(write=True) as db:
            row = db.execute("""
                SELECT f.*, p.thread FROM feedback f JOIN pages p USING (slug)
                WHERE f.status = 'queued' ORDER BY f.saved, f.id LIMIT 1
            """).fetchone()
            if row:
                db.execute("UPDATE feedback SET status = 'sending' WHERE id = ?", (row['id'],))
            return row

    def finish_feedback(self, comment_id, status):
        with self.connect(write=True) as db:
            db.execute("UPDATE feedback SET status = ? WHERE id = ? AND status = 'sending'", (status, comment_id))
