import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import puppeteer from 'puppeteer-core';

const root = mkdtempSync(join(tmpdir(), 'agent-pages-review-'));
const server = spawn('python3', ['-u', '-c',
  'import sys, threading; from server import serve; s = serve(sys.argv[1], sys.argv[1], 0, 0); print(s[0].server_port); threading.Event().wait()',
  root], {cwd: 'server', stdio: ['ignore', 'pipe', 'inherit']});
const lines = createInterface({input: server.stdout});
let browser;
try {
  const [port] = await Promise.race([
    once(lines, 'line'),
    once(server, 'exit').then(([code]) => { throw new Error(`Review server exited: ${code}`); })
  ]);
  const origin = `http://127.0.0.1:${port}`;
  const file = join(root, 'page.html');
  writeFileSync(file, '<html><body><button onclick="this.textContent = \'Clicked\'">Try it</button></body></html>');
  const cli = (...args) => JSON.parse(execFileSync('python3', [
    'cli/pages.py', '--root', root, '--state', root, '--base-url', origin, ...args
  ], {env: {...process.env, T3CODE_THREAD_ID: 'test-thread'}, encoding: 'utf8'}));
  const receipt = cli('publish', file, '--slug', 'review-demo', '--feedback');
  browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    args: process.env.CI && process.platform === 'linux' ? ['--no-sandbox'] : []
  });
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.setViewport({width: 390, height: 844});
  await page.goto(receipt.url);
  assert(await page.$eval('form', form => form.hidden));
  const frame = await (await page.waitForSelector('iframe')).contentFrame();
  await frame.click('button');
  assert.equal(await frame.$eval('button', button => button.textContent), 'Clicked');
  await page.goto(receipt.review_url);
  await page.waitForSelector('textarea', {visible: true});
  await page.type('input', 'Try it');
  await page.type('textarea', 'Clarify the button label.');
  await page.click('form button');
  await page.waitForFunction(() => document.querySelector('[role=status]').textContent.includes('Comment saved'));
  await page.click('summary');
  await page.click('details a');
  await page.waitForSelector('textarea', {visible: true});
  assert.equal(cli('feedback', 'review-demo').length, 1);
  assert.equal(cli('feedback', 'review-demo')[0].anchor, 'Try it');
  assert.deepEqual(errors, []);
  console.log('PASS browser review, sandboxed interaction, feedback and revision navigation');
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null && server.signalCode === null) {
    server.kill();
    await once(server, 'exit');
  }
  rmSync(root, {recursive: true, force: true});
}
