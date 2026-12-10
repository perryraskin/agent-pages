# Tear models

Install the existing npm dependencies and put Bun on PATH. Run
`npm run test:tear` for the models used in CI. They drive the real SQLite
publication and feedback stores and the Python work-status code. The
publication and feedback models overlap operations in concurrent rounds.

The separate lease audit reproduces a pre-existing error. A stored working
record whose `stale_after` timestamp lacks a UTC offset can raise a
`TypeError` during a library read. Timestamps written by the current work
builder include an offset. The audit is outside the passing CI set while the
legacy-input behavior is under review.

```sh
npx tear test tests/tear/lease-audit.tear.ts --test legacy-lease-import --replay tpbt1_VFBCVAEBKF0RD4F5daICAAECAAAAAAACAwAAAADge7DK
```
