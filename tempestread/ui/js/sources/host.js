// Runs Mangayomi extensions: one sandboxed frame per source, started when it is first needed.
// Everything a frame sends is treated as untrusted: requests go to Python, which checks every address.

import { call } from '../api.js';
import { h } from '../dom.js';

const START_TIME = 20_000;
const CALL_TIME = 180_000; // one call of an extension, all its requests included
const BUSY_TIME = 10_000; // computing without a break this long: the frame is stopped
const PARALLEL = 6;
const MOST_QUEUED = 300;

const runners = new Map();

class Runner {
  constructor(id) {
    this.id = id;
    this.calls = new Map();
    this.lastCall = 0;
    this.queue = [];
    this.active = 0;
    this.pong = Date.now();
    this.headers = null;
    this.ready = this.#start();
  }

  async #start() {
    const setup = await call('source_runtime', { source_id: this.id });
    this.setup = setup;
    this.frame = h('iframe', { sandbox: 'allow-scripts', src: 'sources/runner.html', hidden: true, title: setup.name,
                              'aria-hidden': 'true', tabindex: '-1' });
    const loaded = new Promise((resolve, reject) => {
      this.started = { resolve, reject };
      this.startTimer = setTimeout(() => reject(new Error(`${setup.name} did not start`)), START_TIME);
    });
    document.body.append(this.frame);
    try {
      await loaded;
    } catch (problem) {
      this.stop(problem.message);
      throw problem;
    } finally {
      clearTimeout(this.startTimer);
    }
    this.watch = setInterval(() => this.#check(), 2000);
  }

  post(message) {
    this.frame?.contentWindow?.postMessage(message, '*');
  }

  receive(message) {
    if (!message || typeof message !== 'object') return;
    switch (message.type) {
      case 'ready':
        this.post({ type: 'load', code: this.setup.code, source: this.setup.entry, options: this.setup.options, stored: this.setup.stored });
        break;
      case 'loaded':
        if (message.error) this.started?.reject(new Error(`${this.setup.name}: ${message.error}`));
        else this.started?.resolve();
        this.started = null;
        break;
      case 'pong':
        this.pong = Date.now();
        break;
      case 'done': {
        const found = this.calls.get(message.id);
        if (!found) return;
        this.calls.delete(message.id);
        clearTimeout(found.timer);
        if (typeof message.error === 'string') found.reject(new Error(message.error)); else found.resolve(message.result);
        break;
      }
      case 'request':
        if (this.queue.length >= MOST_QUEUED) { this.post({ type: 'answer', id: message.id, error: 'Too many requests' }); return; }
        this.queue.push(message);
        this.#next();
        break;
      case 'store':
        if (typeof message.key === 'string' && typeof message.value === 'string') {
          call('source_store', { source_id: this.id, key: message.key, value: message.value }).catch((problem) => console.warn(problem));
        }
        break;
      case 'log':
        (message.level === 'error' ? console.warn : console.debug)(`[${this.setup?.name}]`, String(message.text));
        break;
      default:
    }
  }

  async #next() {
    while (this.active < PARALLEL && this.queue.length) {
      const message = this.queue.shift();
      this.active++;
      (async () => {
        try {
          const result = await call('source_request', { source_id: this.id, method: String(message.method), url: String(message.url),
            headers: message.headers && typeof message.headers === 'object' ? message.headers : {}, body: message.body ?? null,
            follow: message.follow !== false });
          this.post({ type: 'answer', id: message.id, result });
        } catch (problem) {
          this.post({ type: 'answer', id: message.id, error: problem.message });
        } finally {
          this.active--;
          this.#next();
        }
      })();
    }
  }

  #check() {
    if (!this.calls.size) return;
    if (Date.now() - this.pong > BUSY_TIME) {
      this.stop(`${this.setup.name} stopped answering and was closed`);
      return;
    }
    this.post({ type: 'ping', at: Date.now() });
  }

  async run(method, args) {
    await this.ready;
    if (!this.frame) throw new Error('The extension was closed');
    if (!this.calls.size) this.pong = Date.now();
    const id = ++this.lastCall;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.calls.delete(id);
        reject(new Error(`${this.setup.name} took too long`));
      }, CALL_TIME);
      this.calls.set(id, { resolve, reject, timer });
      this.post({ type: 'call', id, method, args });
    });
  }

  stop(reason = 'The extension was closed') {
    clearInterval(this.watch);
    this.frame?.remove();
    this.frame = null;
    for (const found of this.calls.values()) { clearTimeout(found.timer); found.reject(new Error(reason)); }
    this.calls.clear();
    for (const message of this.queue) this.post({ type: 'answer', id: message.id, error: reason });
    this.queue = [];
    if (runners.get(this.id) === this) runners.delete(this.id);
  }
}

addEventListener('message', (event) => {
  for (const runner of runners.values()) {
    if (runner.frame && event.source === runner.frame.contentWindow) { runner.receive(event.data); return; }
  }
});

function runner(id) {
  let found = runners.get(id);
  if (!found) {
    found = new Runner(id);
    runners.set(id, found);
    found.ready.catch(() => runners.get(id) === found && runners.delete(id));
  }
  return found;
}

/** Call a method of the source's extension, for example run(id, 'getPopular', 1). */
export const run = (id, method, ...args) => runner(id).run(method, args);

/** After a change of settings, a new version or removal: the next call starts the extension again. */
export function stopSource(id) {
  runners.get(id)?.stop();
}

/** What the source was set up with: name, kind (manga or novel), its repository entry. */
export async function sourceSetup(id) {
  const found = runner(id);
  await found.ready;
  return found.setup;
}

/** Headers the extension wants for its pictures, asked once per start. */
async function pictureHeaders(id) {
  const found = runner(id);
  await found.ready;
  if (!found.headers) {
    const base = found.setup.entry?.baseUrl ?? '';
    found.headers = run(id, 'getHeaders', base).then((given) => (given && typeof given === 'object' ? given : {})).catch(() => ({}));
  }
  return found.headers;
}

/** Pages or covers as { url, headers }: the extension's picture headers added, relative addresses made whole. */
export async function withHeaders(id, list) {
  const headers = await pictureHeaders(id);
  const base = runners.get(id)?.setup?.entry?.baseUrl;
  const whole = (url) => {
    try { return new URL(String(url ?? ''), base || undefined).href; } catch { return String(url ?? ''); }
  };
  return list.map((picture) => (typeof picture === 'string'
    ? { url: whole(picture), headers }
    : { url: whole(picture?.url), headers: { ...headers, ...(picture?.headers && typeof picture.headers === 'object' ? picture.headers : {}) } }));
}

/** Addresses on TempestRead's server for pictures of a source (null where there is no picture). */
export async function pictures(id, list) {
  return call('source_pictures', { source_id: id, pictures: await withHeaders(id, list) });
}
