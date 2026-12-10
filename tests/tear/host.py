"""Adapt the real Python stores to Tear over local JSON-lines IPC."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'server'))
import page_work
from publishing import Conflict, Publications

FIXTURE = '<h1>First revision</h1>'
COMMENT_ID = '12345678-1234-4234-8234-000000000001'


class Trial:
    def __init__(self, root, target):
        self.root = Path(root)
        self.target = target
        if target in ('revisions', 'feedback'):
            self.store = Publications(self.root)
            self.store.publish(self.root, 'demo', 'Demo', None, FIXTURE, thread='test-thread')
            self.key = self.store.review_key('demo')

    def observe(self):
        if self.target == 'revisions':
            return {
                'head': self.store.lookup('demo')['revision'],
                'history': [row['revision'] for row in self.store.history('demo')],
                'first': self.store.lookup('demo', 1)['body'],
            }
        if self.target == 'feedback':
            return {'feedback': [{key: row[key] for key in ('id', 'revision', 'status')}
                                 for row in self.store.feedback('demo')]}
        if self.target == 'lease-audit':
            record = page_work.load(self.root, 'demo')
            return {'saved': bool(record)}
        return {}

    def act(self, a):
        op = a['op']
        try:
            if op == 'publish':
                return self.store.publish(self.root, 'demo', 'Demo', None, '<h1>Edited</h1>', expect=a['expect'])
            if op == 'restore':
                return self.store.restore('demo', 1, expect=a['expect'])
            if op == 'read':
                return self.store.lookup('demo', 1)['body']
            if op == 'comment':
                return self.store.add_feedback('demo', self.key, {
                    'id': COMMENT_ID, 'revision': 1, 'anchor': '', 'body': 'Please review',
                })
            if op == 'claim':
                row = self.store.claim_feedback()
                return row['id'] if row else None
            if op == 'finish':
                self.store.finish_feedback(COMMENT_ID, 'delivered')
                return None
            if op == 'lease':
                started = datetime(2026, 1, 1, tzinfo=timezone.utc)
                duration = timedelta(minutes=a['minutes'])
                prior = page_work.new_record(None, 'working', note='Draft', lease_minutes=a['minutes'], now=started)
                renewal = started + duration - timedelta(seconds=1)
                record = page_work.new_record(prior, a['state'], now=renewal)
                return {
                    'stateAtPriorDeadline': page_work.public(record, started + duration)['state'],
                    'endState': page_work.public(record, renewal + duration + timedelta(seconds=1))['state'],
                    'sincePreserved': record['since'] == prior['since'],
                    'note': record['note'],
                }
            if op == 'save-lease':
                started = datetime(2026, 1, 1, tzinfo=timezone.utc)
                record = page_work.new_record(None, 'working', lease_minutes=1, now=started)
                if a['format'] == 'no-offset':
                    record['stale_after'] = record['stale_after'].removesuffix('Z')
                page_work.save(self.root, 'demo', record)
                return None
            if op == 'read-expired-lease':
                record = page_work.load(self.root, 'demo')
                try:
                    return page_work.public(record, datetime(2026, 1, 1, 0, 2, tzinfo=timezone.utc))['state']
                except TypeError as error:
                    return str(error)
            raise ValueError(f'Unknown action: {op}')
        except Conflict:
            return 'conflict'


def run(trial):
    output = Lock()

    def answer(message):
        response = {'id': message['id']}
        try:
            response['value'] = trial.observe() if message['op'] == 'observe' else trial.act(message)
        except Exception as error:
            response['error'] = f'{type(error).__name__}: {error}'
        with output:
            print(json.dumps(response), flush=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        for line in sys.stdin:
            pool.submit(answer, json.loads(line))


if __name__ == '__main__':
    with TemporaryDirectory(prefix='agent-pages-tear-') as root:
        run(Trial(root, sys.argv[1]))
