import { choice, expect, test } from '@anomaly/tear/mbt';
import { python } from './python';

type Action = {op: 'save-lease'; format: 'utc' | 'no-offset'} | {op: 'read-expired-lease'};
const work = python<Action, string | null, {saved: boolean}>('lease-audit');

// Run separately while tolerance of offsetless timestamps is under review.
export default test<Action, undefined, {work: typeof work}>({
  id: 'legacy-lease-import',
  maxSteps: 6,
  hosts: {work},
  choices(w) {
    const actions = [
      choice<Action>({op: 'save-lease', format: 'utc'}),
      choice<Action>({op: 'save-lease', format: 'no-offset'}),
    ];
    if (w.snapshots.work.saved) actions.push(choice<Action>({op: 'read-expired-lease'}, 3));
    return actions;
  },
  act(w, action) { w.hosts.work.send(action); },
  reply(_w, sent, value) {
    if (sent.action.op === 'read-expired-lease') {
      expect(value, 'expired-imported-lease-remains-readable').toEqual('stalled');
    }
  },
});
