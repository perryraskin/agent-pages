from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parents[1]))
from publishing import Conflict
from send_page import reference
from server import serve

PROJECT = Path(__file__).resolve().parents[2]
CLI = PROJECT / 'cli/pages.py'
HTML = '<html><head><title>Private example</title></head><body><h1>First draft</h1></body></html>'


class PublishingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'state'
        servers = serve(self.root, self.state, 0, 0)
        for server in servers:
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.private, self.public = [f'http://127.0.0.1:{server.server_port}' for server in servers]
        self.store = servers[0].store.publications
        self.source = self.root / 'test.html'
        self.source.write_text(HTML, encoding='utf-8')

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(CLI), '--state', str(self.state), '--root', str(self.root),
                               '--base-url', self.private, *args],
                              capture_output=True, text=True, env=env, check=True)

    def request(self, path, data=None, key='', origin=None):
        headers = {'X-Page-Review': key}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        req = Request((origin or self.private) + path, headers=headers,
                      data=json.dumps(data).encode() if data is not None else None)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, response.read().decode(), response.headers
        except HTTPError as response:
            return response.code, response.read().decode(), response.headers

    def publish(self, *flags):
        result = self.cli('publish', str(self.source), '--slug', 'demo', '--title', 'Project Review', *flags,
                          env={**os.environ, 'T3CODE_THREAD_ID': 'test-thread'})
        return json.loads(result.stdout)

    def test_cli_publish_restore_library_and_native_reference(self):
        receipt = self.publish('--tag', 'Planning')
        self.assertEqual(receipt, {'slug': 'demo', 'revision': 1, 'url': self.private + '/p/demo'})
        self.assertIn('First draft', self.request('/v1/pages/demo/content')[1])
        status, body, _ = self.request('/v1/pages?q=project&tag=planning')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['pages'][0]['title'], 'Project Review')
        self.assertIn('First draft', reference('demo', self.root, self.state)['html'])
        (self.state / 'public-url.txt').write_text('https://snapshots.example')
        share_data = json.dumps({'slug': 'demo', 'days': 1}).encode()
        share_request = Request(self.private + '/v1/shares', data=share_data, headers={'X-Hermes-Client': 'ios'})
        with urlopen(share_request, timeout=5) as response:
            snapshot_path = '/s/' + json.load(response)['url'].rsplit('/', 1)[1]
        self.source.write_text(HTML.replace('First draft', 'Second draft'), encoding='utf-8')
        update = self.cli('publish', str(self.source), '--slug', 'demo', '--expect', '1')
        self.assertEqual(json.loads(update.stdout)['revision'], 2)
        self.assertIn('Second draft', self.request('/v1/pages/demo/content')[1])
        _, filtered, _ = self.request('/v1/pages?q=project&tag=planning')
        self.assertEqual(json.loads(filtered)['pages'][0]['title'], 'Project Review')
        self.assertIn('First draft', self.request('/p/demo/render/1')[1])
        self.assertIn('First draft', self.request(snapshot_path, origin=self.public)[1])
        restored = json.loads(self.cli('restore', 'demo', '1', '--expect', '2').stdout)
        self.assertEqual(restored, {**receipt, 'revision': 3})
        history = json.loads(self.cli('history', 'demo').stdout)
        self.assertEqual([entry['revision'] for entry in history], [3, 2, 1])
        self.assertEqual(history[0]['restored_from'], 1)
        self.assertIn('First draft', self.request('/v1/pages/demo/content')[1])
        self.assertEqual(self.request('/p/demo', origin=self.public)[0], 404)
        self.assertEqual(self.request('/p/demo/render/1', origin=self.public)[0], 404)
        self.assertEqual(self.request('/p/demo?revision=99999999999999999999')[0], 400)

    def test_snapshot_rejects_nonstring_slug(self):
        (self.state / 'public-url.txt').write_text('https://snapshots.example')
        data = json.dumps({'slug': ['demo'], 'days': 1}).encode()
        request = Request(self.private + '/v1/shares', data=data, headers={'X-Hermes-Client': 'ios'})
        with self.assertRaises(HTTPError) as response:
            urlopen(request, timeout=5)
        self.assertEqual(response.exception.code, 400)
        response.exception.close()

    def test_publish_conflicts_preserve_existing_and_concurrent_changes(self):
        (self.root / 'src/legacy').mkdir(parents=True)
        with self.assertRaises(Conflict):
            self.store.publish(self.root, 'legacy', 'Legacy', None, HTML)
        self.publish()
        def save(index):
            try:
                return self.store.publish(self.root, 'demo', str(index), None, HTML, expect=1)
            except Conflict:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(save, [0, 1]), [2, None])
        self.assertEqual([row['revision'] for row in self.store.history('demo')], [2, 1])
        with self.assertRaises(Conflict):
            self.store.restore('demo', 1, expect=1)
        self.assertEqual(self.store.lookup('demo')['revision'], 2)

    def test_feedback_is_pinned_idempotent_and_relayed_once(self):
        receipt = self.publish('--feedback')
        key = receipt['review_url'].split('#')[1]
        self.assertNotIn(key, self.request('/p/demo')[1])
        data = {'id': str(uuid4()), 'revision': 1, 'anchor': 'First draft', 'body': 'Please revise'}
        path = '/p/demo/feedback'
        self.assertEqual(self.request(path, data)[0], 403)
        self.assertEqual(self.request(path, data, key, origin=self.public)[0], 404)
        self.assertEqual(self.request(path, {**data, 'revision': 404}, key)[0], 400)
        self.assertEqual(self.request(path, {**data, 'body': '\ud800'}, key)[0], 400)
        self.publish('--expect', '1')
        with self.assertRaises(Conflict):
            self.store.publish(self.root, 'demo', 'Wrong thread', None, HTML, expect=2, thread='other-thread')
        self.assertEqual(self.request(path, data, key)[0], 202)
        self.assertEqual(self.request(path, data, key)[0], 202)
        self.assertEqual(self.request(path, {**data, 'body': 'Changed'}, key)[0], 409)
        fake_t3 = self.root / 't3'
        payload = self.root / 'received'
        fake_t3.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$RELAY_RECEIPT"\ncat >> "$RELAY_RECEIPT"\n')
        fake_t3.chmod(0o700)
        env = {**os.environ, 'RELAY_RECEIPT': str(payload), 'PATH': str(self.root) + os.pathsep + os.environ['PATH']}
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.cli, 'relay', env=env) for _ in range(2)]
            receipts = [row for future in futures for row in json.loads(future.result().stdout)]
        self.assertEqual(receipts, [{'id': data['id'], 'status': 'delivered'}])
        self.assertTrue(payload.read_text().startswith('thread\nsend\ntest-thread\n-\n'))
        self.assertEqual(payload.read_text().count(data['id']), 1)
        self.assertIn('"revision": 1', payload.read_text())
        self.assertEqual(json.loads(self.request(path, data, key)[1])['status'], 'delivered')
        failure = {**data, 'id': str(uuid4())}
        self.assertEqual(self.request(path, failure, key)[0], 202)
        fake_t3.write_text('#!/bin/sh\nexit 1\n')
        self.assertEqual(json.loads(self.cli('relay', env=env).stdout),
                         [{'id': failure['id'], 'status': 'uncertain'}])
        self.assertEqual(json.loads(self.cli('relay', env=env).stdout), [])
