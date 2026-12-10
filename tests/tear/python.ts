import { host } from '@anomaly/tear/mbt';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

type Waiter = { resolve(value: unknown): void; reject(error: Error): void };

class PythonTrial {
  private child;
  private outstanding = new Map<number, Waiter>();
  private nextID = 0;
  private closed: Promise<void>;

  constructor(target: string) {
    const program = fileURLToPath(new URL('./host.py', import.meta.url));
    this.child = spawn('python3', ['-u', program, target], {stdio: ['pipe', 'pipe', 'inherit']});
    const fail = (error: Error) => {
      for (const waiter of this.outstanding.values()) waiter.reject(error);
      this.outstanding.clear();
    };
    this.closed = new Promise(resolve => {
      this.child.once('close', code => {
        fail(new Error(`Python host exited with status ${code}`));
        resolve();
      });
    });
    this.child.on('error', fail);
    this.child.stdin.on('error', fail);
    createInterface({input: this.child.stdout}).on('line', line => {
      const reply = JSON.parse(line);
      const waiter = this.outstanding.get(reply.id);
      this.outstanding.delete(reply.id);
      if (reply.error) waiter?.reject(new Error(reply.error));
      else waiter?.resolve(reply.value);
    });
  }

  ask<T>(action: object): Promise<T> {
    const id = this.nextID++;
    return new Promise((resolve, reject) => {
      this.outstanding.set(id, {resolve: value => resolve(value as T), reject});
      this.child.stdin.write(JSON.stringify({...action, id}) + '\n');
    });
  }

  close() {
    this.child.stdin.end();
    return this.closed;
  }
}

export function python<A extends {op: string}, R, S>(target: string) {
  return host<PythonTrial, A, R, S>({
    open: () => new PythonTrial(target),
    act: (trial, action) => trial.ask<R>(action),
    observe: trial => trial.ask<S>({op: 'observe'}),
    close: trial => trial.close(),
  });
}
