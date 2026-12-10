import { choice, expect, test } from '@anomaly/tear/mbt';
import { python } from './python';

type Action = {op: 'lease'; state: 'working' | 'done'; minutes: number};
type Reply = {stateAtPriorDeadline: string; endState: string; sincePreserved: boolean; note: string};
const work = python<Action, Reply, Record<string, never>>('leases');

export default test<Action, undefined, {work: typeof work}>({
  id: 'legacy-work-leases',
  maxSteps: 8,
  hosts: {work},
  choices: () => [
    choice<Action>({op: 'lease', state: 'working', minutes: 1}),
    choice<Action>({op: 'lease', state: 'working', minutes: 1440}),
    choice<Action>({op: 'lease', state: 'done', minutes: 1}),
  ],
  act(w, action) { w.hosts.work.send(action); },
  reply(_w, sent, value) {
    const reply = value as Reply;
    const working = sent.action.state === 'working';
    expect(reply.stateAtPriorDeadline, 'renewal-extends-original-deadline').toEqual(sent.action.state);
    expect(reply.endState, 'only-working-status-can-stall').toEqual(working ? 'stalled' : 'done');
    expect(reply.sincePreserved, 'heartbeat-keeps-original-start').toEqual(working);
    expect(reply.note, 'state-transition-clears-previous-note').toEqual(working ? 'Draft' : '');
  },
});
