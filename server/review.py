"""Browser review chrome. The published document runs in a separate sandbox."""
import base64
import hashlib
import html

REVIEW_SCRIPT = """
const form = document.querySelector('form');
const result = document.querySelector('[role=status]');
const button = form.querySelector('button');
let key;
let pending;
function updateReviewLink() {
  key = location.hash.slice(1);
  form.hidden = !/^[A-Za-z0-9_-]{43}$/.test(key);
  form.reset();
  pending = undefined;
  result.textContent = '';
  for (const link of document.querySelectorAll('[data-review-link]')) {
    link.hash = form.hidden ? '' : key;
  }
}
updateReviewLink();
window.addEventListener('hashchange', updateReviewLink);
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (form.hidden || button.disabled) return;
  button.disabled = true;
  result.textContent = 'Submitting…';
  const values = {anchor: form.anchor.value, body: form.body.value};
  if (!pending || pending.anchor !== values.anchor || pending.body !== values.body) {
    pending = {...values, id: crypto.randomUUID(), revision: Number(form.dataset.revision)};
  }
  try {
    const response = await fetch(location.pathname.replace(/\\/$/, '') + '/feedback', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Page-Review': key},
      body: JSON.stringify(pending)
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not submit feedback.');
    form.reset();
    pending = undefined;
    result.textContent = {
      queued: 'Comment saved for the publishing agent.',
      sending: 'The relay is sending your comment.',
      delivered: 'Comment delivered to the publishing thread.',
      uncertain: 'Comment saved. Relay delivery needs checking.'
    }[data.status] || 'Comment saved.';
  } catch (error) {
    result.textContent = error.message || 'Could not submit feedback.';
  } finally {
    button.disabled = false;
  }
});
"""
script_hash = base64.b64encode(hashlib.sha256(REVIEW_SCRIPT.encode()).digest()).decode()
VIEWER_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; frame-src 'self'; connect-src 'self'; "
    f"script-src 'sha256-{script_hash}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
DOCUMENT_CSP = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data:; media-src data: blob:; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'"
)


def viewer(page, history):
    slug = page['slug']
    revision = page['revision']
    title = html.escape(page['title'])
    links = ''.join(
        f'<li><a href="?revision={entry["revision"]}" data-review-link>'
        f'Revision {entry["revision"]}</a> {html.escape(entry["title"])}</li>'
        for entry in history
    )
    latest = (f'<a href="/p/{slug}" data-review-link>Open latest revision</a>'
              if revision != page['head'] else '')
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; font: 16px/1.5 system-ui, sans-serif; }}
body {{ display: grid; grid-template-rows: auto minmax(55dvh, 1fr) auto; min-height: 100dvh; margin: 0; }}
header, footer {{ padding: .75rem clamp(.85rem, 3vw, 2rem); }}
header {{ display: flex; align-items: baseline; flex-wrap: wrap; gap: .35rem 1rem; }}
h1 {{ margin: 0; font: 1.3rem Georgia, serif; }}
header span {{ font-size: .875rem; }}
iframe {{ display: block; width: 100%; height: 100%; border: 0; border-block: 1px solid GrayText; }}
form {{ max-width: 40rem; }}
label {{ display: block; margin: .6rem 0; }}
input, textarea {{ box-sizing: border-box; display: block; width: 100%; font: inherit; }}
button {{ padding: .4rem .75rem; font: inherit; }}
summary {{ cursor: pointer; }}
</style>
<header><h1>{title}</h1><span>Revision {revision}</span>{latest}</header>
<iframe title="{title}" sandbox="allow-scripts" src="/p/{slug}/render/{revision}"></iframe>
<footer>
<form hidden data-revision="{revision}">
<label>Section or quoted text (optional)<input name="anchor" maxlength="300"></label>
<label>Comment<textarea name="body" rows="3" maxlength="2000" required></textarea></label>
<button type="submit">Send to publishing agent</button>
<p role="status" aria-live="polite"></p>
</form>
<details><summary>Revision history</summary><ol>{links}</ol></details>
</footer>
<script>{REVIEW_SCRIPT}</script>
</html>"""
