# Testing changes in Agent Pages

Run the regular tests and `npm run test:tear` after changes. Tear models need
Bun on PATH. For a new model, read the [Tear skill](https://raw.githubusercontent.com/anomalyco/tear/dev/skills/tear/SKILL.md).
Start with a small model against real code, use concurrent rounds when calls
can overlap, and track model state only for facts the app cannot expose.
Reproduce findings with the printed replay command. Keep a regression model
or example for behaviour that changes.
