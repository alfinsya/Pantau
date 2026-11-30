import { api, ApiError } from "./api";

type Pending = {
  start: () => void;
  reject: (error: unknown) => void;
  signal?: AbortSignal | null;
};
let active = 0;
const waiting: Pending[] = [];
function pump() {
  while (active < 2 && waiting.length) {
    const task = waiting.shift()!;
    if (task.signal?.aborted) {
      task.reject(new DOMException("Aborted", "AbortError"));
      continue;
    }
    active++;
    task.start();
  }
}
function delay(ms: number, signal?: AbortSignal | null) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, ms);
    function abort() {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    signal?.addEventListener("abort", abort, { once: true });
  });
}
export function chartRequest<T>(
  path: string,
  options: RequestInit,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const signal = options.signal;
    const task: Pending = {
      signal,
      reject,
      start: () => {
        signal?.removeEventListener("abort", abort);
        void (async () => {
          try {
            for (let attempt = 0; ; attempt++) {
              try {
                resolve(await api<T>(path, options));
                break;
              } catch (error) {
                if (
                  !(error instanceof ApiError) ||
                  error.status !== 429 ||
                  attempt >= 2
                )
                  throw error;
                await delay(600 * (attempt + 1), signal);
              }
            }
          } catch (error) {
            reject(error);
          } finally {
            active--;
            pump();
          }
        })();
      },
    };
    function abort() {
      const index = waiting.indexOf(task);
      if (index >= 0) waiting.splice(index, 1);
      reject(new DOMException("Aborted", "AbortError"));
    }
    signal?.addEventListener("abort", abort, { once: true });
    waiting.push(task);
    pump();
  });
}
