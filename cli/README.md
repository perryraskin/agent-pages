# Agent Pages CLI

Run the CLI on the same host as the private library. Use the same `--state` and
`--root` as the server, or set `AGENT_PAGES_STATE` and `AGENT_PAGES_ROOT`.
Set `AGENT_PAGES_BASE_URL` to the private server's HTTPS origin. The default
is the local development listener at `http://127.0.0.1:9133`.

```sh
python3 cli/pages.py publish apps/web/build/form.html --slug review --title "Project review"
python3 cli/pages.py history review
python3 cli/pages.py publish revised.html --slug review --title "Project review" --expect 1
python3 cli/pages.py restore review 1 --expect 2
```

Publish a trusted, self-contained UTF-8 HTML file up to 4 MiB. Bundle scripts
inline and embed assets as data URLs for the isolated browser viewer. Each
publish returns a stable private URL. Every revision is immutable and may be
opened from its history. An update or restore requires the current revision
number so a stale edit cannot overwrite newer work. Restoring creates a new
revision. Updates retain the current title and tags unless you supply new ones.
Use a new slug for existing file-backed Pages.

Published Pages also appear in the existing iOS library and follow its usual
card and snapshot flows. The delivery helper can export a published Page from
the same state directory with `python3 server/send_page.py review --state .state`.
The existing size limit for the native delivery helper still applies.

## Feedback to the publishing agent

Run publish with `--feedback` from the T3 thread that should receive the
comments. For an existing publication, pass the current revision with
`--expect`.

```sh
python3 cli/pages.py publish review.html --slug review --feedback
python3 cli/pages.py feedback review
python3 cli/pages.py relay
# Or keep a relay running on the publishing host while gathering feedback:
python3 cli/pages.py relay --watch
```

Share the returned `review_url` only with intended reviewers. Anyone who can
reach the private server and holds that link can send feedback. The ordinary
`url` is for reading. The form attaches the displayed revision and optionally
a section name or quote, then queues the comment. Run the relay on the host
with the publishing T3 session and CLI access. Without the relay, comments
remain available through `feedback`. The T3 binding stays with the Page across
updates and restores. Open the review link in a browser for feedback from an
iMessage conversation.

If a relay exits during a send, inspect `feedback SLUG` and the destination
thread. A `sending` or `uncertain` entry will not be sent again automatically.
`delivered` means T3 accepted the message, and the agent may still be busy.
