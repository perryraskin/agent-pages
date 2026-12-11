import { assert, choice, expect, test } from '@anomaly/tear/mbt';
import { python } from './python';

type Action = {op: 'comment' | 'claim' | 'finish'};
type Snapshot = {feedback: {id: string; revision: number; status: string}[]};
const store = python<Action, string | null, Snapshot>('feedback');

export default test<Action, {claimed: boolean}, {store: typeof store}>({
  id: 'feedback-relay',
  maxSteps: 10,
  concurrency: 2,
  hosts: {store},
  state: () => ({claimed: false}),
  choices: () => [
    choice<Action>({op: 'comment'}, 3),
    choice<Action>({op: 'claim'}, 3),
    choice<Action>({op: 'finish'}),
  ],
  act(w, action) { w.hosts.store.send(action); },
  reply(w, sent, value) {
    if (sent.action.op === 'claim' && value) {
      assert(!w.state.claimed, 'comment-claimed-only-once');
      w.state.claimed = true;
    }
  },
  check(w) {
    const comments = w.snapshots.store.feedback;
    assert(comments.length <= 1, 'replays-create-at-most-one-comment');
    if (comments.length) {
      expect(comments[0].revision, 'comment-retains-revision').toEqual(1);
      expect(comments[0].status !== 'queued', 'only-claimed-comments-leave-queue').toEqual(w.state.claimed);
    }
  },
});
