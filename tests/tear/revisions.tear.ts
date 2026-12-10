import { assert, choice, expect, test } from '@anomaly/tear/mbt';
import { python } from './python';

type Action = {op: 'publish' | 'restore'; expect: number} | {op: 'read'};
type Snapshot = {head: number; history: number[]; first: string};
const store = python<Action, number | string, Snapshot>('revisions');

export default test<Action, {commits: number[]}, {store: typeof store}>({
  id: 'publication-revisions',
  maxSteps: 10,
  concurrency: 2,
  hosts: {store},
  state: () => ({commits: []}),
  choices(w) {
    const head = w.snapshots.store.head;
    return [
      choice<Action>({op: 'publish', expect: head}, 3),
      choice<Action>({op: 'restore', expect: head}, 3),
      choice<Action>({op: 'publish', expect: Math.max(0, head - 1)}),
      choice<Action>({op: 'read'}),
    ];
  },
  act(w, action) { w.hosts.store.send(action); },
  reply(w, sent, value) {
    const action = sent.action;
    if (action.op === 'read') {
      expect(value, 'first-revision-read').toEqual('<h1>First revision</h1>');
    } else if (value !== 'conflict') {
      const revision = value as number;
      expect(revision, 'commit-follows-expected-head').toEqual(action.expect + 1);
      assert(!w.state.commits.includes(revision), 'one-commit-per-revision');
      w.state.commits.push(revision);
    }
  },
  check(w) {
    const {head, history, first} = w.snapshots.store;
    expect(history, 'all-commits-retained').toEqual([1, ...w.state.commits].sort((a, b) => b - a));
    expect(head, 'latest-commit-is-head').toEqual(history[0]);
    expect(first, 'first-revision-immutable').toEqual('<h1>First revision</h1>');
  },
});
