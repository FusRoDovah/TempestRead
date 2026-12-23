// What Mangayomi extensions expect to find: MProvider, Client, Document, Element, SharedPreferences and
// a few helpers. Follows TempestPlayer's Prelude.js. This frame is sandboxed (origin "null"); everything
// it may do goes through messages to TempestRead's page, which checks them.
(() => {
  'use strict';
  const C = self.TempestCrypto;
  delete self.TempestCrypto;
  const host = window.parent;
  const send = (message) => host.postMessage(message, '*');
  const provide = (name, value) => Object.defineProperty(globalThis, name, { value, writable: true, configurable: true });

  let source = {};
  let options = {};
  let stored = {};
  let extensionClass = null;
  let extension = null;

  const show = (value) => {
    if (typeof value === 'string') return value;
    if (value instanceof Error) return String(value);
    try {
      const json = JSON.stringify(value);
      if (json !== undefined) return json;
    } catch { /* shown as text below */ }
    return String(value);
  };
  const log = (level) => (...values) => send({ type: 'log', level, text: values.map(show).join(' ').slice(0, 4000) });
  provide('console', { log: log('log'), info: log('log'), debug: log('log'), warn: log('warn'), error: log('error') });

  // --- Text helpers, named after Kotlin's ---
  const extend = (name, value) => Object.defineProperty(String.prototype, name, { value, writable: true, configurable: true });
  extend('substringAfter', function (pattern) {
    const at = this.indexOf(pattern);
    return at < 0 ? String(this) : this.substring(at + pattern.length);
  });
  extend('substringAfterLast', function (pattern) { return this.split(pattern).pop(); });
  extend('substringBefore', function (pattern) {
    const at = this.indexOf(pattern);
    return at < 0 ? String(this) : this.substring(0, at);
  });
  extend('substringBeforeLast', function (pattern) {
    const at = this.lastIndexOf(pattern);
    return at < 0 ? String(this) : this.substring(0, at);
  });
  extend('substringBetween', function (left, right) {
    const start = this.indexOf(left);
    if (start < 0) return '';
    const end = this.indexOf(right, start + left.length);
    return end < 0 ? '' : this.substring(start + left.length, end);
  });

  // --- Selectors: CSS as the browser knows it, plus what jsoup adds (:contains, :eq, [a!=b], ...) ---
  const CUSTOM = new Set(['contains', 'containsOwn', 'containsData', 'containsWholeText', 'containsWholeOwnText',
    'matches', 'matchesOwn', 'matchesWholeText', 'matchesWholeOwnText', 'eq', 'lt', 'gt']);
  const NESTED = new Set(['not', 'is', 'where', 'has']);
  const MAYBE_CUSTOM = /:(contains|matches|eq|lt|gt)|!=/;

  /** Calls visit(index, char) for characters outside quotes, brackets and parentheses. */
  function walk(text, visit) {
    let depth = 0;
    let quote = '';
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (c === '\\') { i++; continue; }
      if (quote) { if (c === quote) quote = ''; continue; }
      if (c === '"' || c === "'") { quote = c; continue; }
      if (c === '(' || c === '[') { if (depth === 0) visit(i, c); depth++; continue; }
      if (c === ')' || c === ']') { depth = Math.max(0, depth - 1); continue; }
      if (depth === 0) visit(i, c);
    }
  }

  /** Where the bracket that opens at `at` is closed. */
  function closing(text, at) {
    const open = text[at];
    const close = open === '(' ? ')' : ']';
    let depth = 0;
    let quote = '';
    for (let i = at; i < text.length; i++) {
      const c = text[i];
      if (c === '\\') { i++; continue; }
      if (quote) { if (c === quote) quote = ''; continue; }
      if (c === '"' || c === "'") { quote = c; continue; }
      if (c === open) depth++;
      else if (c === close && --depth === 0) return i;
    }
    throw new Error('Unclosed bracket');
  }

  function splitList(text) {
    const parts = [];
    let from = 0;
    walk(text, (i, c) => { if (c === ',') { parts.push(text.slice(from, i)); from = i + 1; } });
    parts.push(text.slice(from));
    return parts.map((part) => part.trim()).filter(Boolean);
  }

  /** "div > a.b:contains(x)" → [{ comb: ' ', compound: 'div' }, { comb: '>', compound: 'a.b:contains(x)' }] */
  function complex(text) {
    const marks = new Map();
    walk(text, (i, c) => { if (/[\s>+~]/.test(c)) marks.set(i, c); });
    const parts = [];
    let buffer = '';
    let comb = ' ';
    let pending = null;
    for (let i = 0; i < text.length; i++) {
      const mark = marks.get(i);
      if (mark !== undefined) {
        if (/\s/.test(mark)) pending ??= ' ';
        else pending = mark;
        continue;
      }
      if (pending !== null) {
        if (buffer) { parts.push({ comb, compound: buffer }); buffer = ''; }
        comb = pending;
        pending = null;
      }
      buffer += text[i];
    }
    if (buffer) parts.push({ comb, compound: buffer });
    if (!parts.length) throw new Error('Empty selector');
    return parts;
  }

  const unquoted = (value) => {
    const text = value.trim();
    return /^(['"]).*\1$/s.test(text) ? text.slice(1, -1) : text;
  };
  const ownText = (element) => Array.from(element.childNodes, (n) => (n.nodeType === 3 ? n.data : '')).join('');
  const siblingIndex = (element) => {
    let index = 0;
    for (let other = element.previousElementSibling; other; other = other.previousElementSibling) index++;
    return index;
  };

  function customFilter(name, given) {
    const value = unquoted(given);
    const lower = value.toLowerCase();
    switch (name) {
      case 'contains': return (e) => e.textContent.toLowerCase().includes(lower);
      case 'containsOwn': return (e) => ownText(e).toLowerCase().includes(lower);
      case 'containsData': return (e) => ['script', 'style'].includes(e.localName) && e.textContent.toLowerCase().includes(lower);
      case 'containsWholeText': return (e) => e.textContent.includes(value);
      case 'containsWholeOwnText': return (e) => ownText(e).includes(value);
      case 'eq': case 'lt': case 'gt': {
        const n = Number.parseInt(given.trim(), 10);
        if (Number.isNaN(n)) throw new Error('Not a number');
        return name === 'eq' ? (e) => siblingIndex(e) === n : name === 'lt' ? (e) => siblingIndex(e) < n : (e) => siblingIndex(e) > n;
      }
      case 'not': return (e) => !matchesList(e, given);
      case 'is': case 'where': return (e) => matchesList(e, given);
      case 'has': return (e) => select(e, given, true).length > 0;
      default: {
        const pattern = new RegExp(value, name === 'matches' || name === 'matchesOwn' ? 'i' : '');
        const own = name === 'matchesOwn' || name === 'matchesWholeOwnText';
        return (e) => pattern.test(own ? ownText(e) : e.textContent);
      }
    }
  }

  /** One compound selector: the part the browser understands, and filters for the rest. */
  function compound(text) {
    let native = '';
    const filters = [];
    let i = 0;
    const tops = new Set();
    walk(text, (at, c) => { if (c === ':' || c === '[') tops.add(at); });
    while (i < text.length) {
      if (tops.has(i) && text[i] === '[') {
        const end = closing(text, i);
        const inner = text.slice(i + 1, end);
        const unequal = /^\s*([^\s=!~|^$*\]]+)\s*!=(.*)$/s.exec(inner);
        if (unequal) {
          const value = unquoted(unequal[2]);
          filters.push((e) => e.getAttribute(unequal[1]) !== value);
        } else {
          native += text.slice(i, end + 1);
        }
        i = end + 1;
        continue;
      }
      if (tops.has(i) && text[i] === ':' && text[i + 1] !== ':') {
        const name = /^[\w-]*/.exec(text.slice(i + 1))[0];
        let end = i + 1 + name.length;
        let given = null;
        if (text[end] === '(') {
          const close = closing(text, end);
          given = text.slice(end + 1, close);
          end = close + 1;
        }
        if (CUSTOM.has(name) || (NESTED.has(name) && given !== null && MAYBE_CUSTOM.test(given))) {
          if (given === null) throw new Error(`:${name} needs a value`);
          filters.push(customFilter(name, given));
        } else {
          native += text.slice(i, end);
        }
        i = end;
        continue;
      }
      native += text[i];
      i++;
    }
    return { native: native.trim() || '*', filters };
  }

  const inOrder = (a, b) => (a === b ? 0 : a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);

  function selectSlow(root, text) {
    const found = new Set();
    for (const group of splitList(text)) {
      let current = [root];
      complex(group).forEach(({ comb, compound: part }, index) => {
        const { native, filters } = compound(part);
        const next = new Set();
        const keep = (match) => { if (filters.every((passes) => passes(match))) next.add(match); };
        for (const element of current) {
          if ((comb === '+' || comb === '~') && element.nodeType === 1) {
            // querySelectorAll only finds what is inside; siblings are walked here
            for (let other = element.nextElementSibling; other; other = comb === '~' ? other.nextElementSibling : null) {
              if (other.matches(native)) keep(other);
            }
            continue;
          }
          const query = index === 0 && comb === ' ' ? native : `:scope ${comb === ' ' ? '' : comb} ${native}`;
          for (const match of element.querySelectorAll(query)) keep(match);
        }
        current = [...next];
      });
      current.forEach((element) => found.add(element));
    }
    return [...found].sort(inOrder);
  }

  function matchesList(element, text) {
    if (!MAYBE_CUSTOM.test(text)) return element.matches(text);
    return selectSlow(element.ownerDocument, text).includes(element);
  }

  function select(root, selector, first) {
    const text = String(selector).trim();
    if (!root || !text) return [];
    try {
      if (!MAYBE_CUSTOM.test(text)) {
        const query = /^[>+~]/.test(text) ? `:scope ${text}` : text;
        if (first) {
          const one = root.querySelector(query);
          return one ? [one] : [];
        }
        return [...root.querySelectorAll(query)];
      }
      const all = selectSlow(root, text);
      return first ? all.slice(0, 1) : all;
    } catch (problem) {
      console.warn(`Unknown selector ${text} (${problem.message})`);
      return []; // finds nothing, as in Mangayomi
    }
  }

  // --- Pages. A missing element is an Element whose values are empty. ---
  const element = (node) => new Element(node);
  const firstMatch = (text, pattern) => pattern.exec(text)?.[1] ?? '';
  const noXPath = () => { throw new Error('XPath is not supported by TempestRead'); };
  const top = (node) => (node?.nodeType === 9 ? node.documentElement : node);

  class PageNode {
    #node;
    constructor(node) { this.#node = node ?? null; }
    get text() { return top(this.#node)?.textContent ?? ''; }
    get outerHtml() { return top(this.#node)?.outerHTML ?? ''; }
    get innerHtml() { return top(this.#node)?.innerHTML ?? ''; }
    get children() { return Array.from(this.#node?.children ?? [], element); }
    select(selector) { return select(this.#node, selector, false).map(element); }
    selectFirst(selector) { return element(select(this.#node, selector, true)[0]); }
    getElementsByTagName(name) { return this.select(name); }
    getElementsByClassName(name) { return this.select(`.${String(name).trim().split(/\s+/).map((c) => CSS.escape(c)).join('.')}`); }
    attr(name) { return this.#node?.getAttribute?.(String(name)) ?? ''; }
    hasAttr(name) { return this.#node?.hasAttribute?.(String(name)) ?? false; }
    xpath() { noXPath(); }
    xpathFirst() { noXPath(); }
    get localName() { return this.#node?.localName ?? ''; }
    get parent() { return element(this.#node?.parentElement); }
    get nextElementSibling() { return element(this.#node?.nextElementSibling); }
    get previousElementSibling() { return element(this.#node?.previousElementSibling); }
    // Browser names some repositories use; like in a browser, what is not there is null
    querySelectorAll(selector) { return this.select(selector); }
    querySelector(selector) { const found = select(this.#node, selector, true)[0]; return found ? element(found) : null; }
    closest(selector) {
      try { const found = this.#node?.closest?.(String(selector)); return found ? element(found) : null; } catch { return null; }
    }
    get parentElement() { const found = this.#node?.parentElement; return found ? element(found) : null; }
  }
  class Element extends PageNode {
    get className() { return this.attr('class'); }
    get namespaceUri() { return this.localName ? 'http://www.w3.org/1999/xhtml' : ''; }
    get getSrc() { return firstMatch(this.outerHtml, /src="([^"]+)"/); }
    get getImg() { return firstMatch(this.outerHtml, /img="([^"]+)"/); }
    get getHref() { return firstMatch(this.outerHtml, /href="([^"]+)"/); }
    get getDataSrc() { return firstMatch(this.outerHtml, /data-src="([^"]+)"/); }
  }
  const parser = new DOMParser();
  class Document extends PageNode {
    // DOMParser makes an inert document: its scripts never run and its pictures are never loaded.
    constructor(html) { super(parser.parseFromString(String(html ?? ''), 'text/html')); }
    get body() { return this.selectFirst('body'); }
    get head() { return this.selectFirst('head'); }
    get documentElement() { return this.selectFirst('html'); }
    getElementById(id) { return this.selectFirst(`[id="${String(id).replace(/["\\]/g, '\\$&')}"]`); }
  }
  provide('Document', Document);
  provide('Element', Element);

  // --- Network: every request is made by TempestRead, with the source's rules ---
  const waiting = new Map();
  let lastId = 0;
  const ask = (message) => new Promise((resolve, reject) => {
    const id = ++lastId;
    waiting.set(id, { resolve, reject });
    send({ ...message, id });
  });
  const encodeForm = (fields) => Object.entries(fields)
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`).join('&');
  const plainHeaders = (headers) => {
    const result = {};
    for (const [key, value] of Object.entries(headers ?? {})) if (value !== undefined && value !== null) result[key] = String(value);
    return result;
  };
  class Client {
    constructor(given) { this.reqcopyWith = given; }
    #send(method, url, given, body) {
      const headers = plainHeaders(given);
      const typeName = Object.keys(headers).find((key) => key.toLowerCase() === 'content-type') ?? 'Content-Type';
      let type = headers[typeName] ?? '';
      const isJson = type.includes('application/json');
      let content = null;
      if (typeof body === 'string') {
        content = body;
        type ||= 'text/plain; charset=utf-8';
      } else if (Array.isArray(body) && !isJson) {
        content = body.map((b) => Number(b) & 0xff); // bytes
      } else if (body !== undefined && body !== null) {
        content = isJson ? JSON.stringify(body) : encodeForm(body);
        type ||= 'application/x-www-form-urlencoded; charset=utf-8';
      }
      if (content !== null && type) headers[typeName] = type;
      return ask({ type: 'request', method, url: String(url), headers, body: content, follow: this.reqcopyWith?.followRedirects !== false });
    }
    async head(url, headers) { return this.#send('HEAD', url, headers); }
    async get(url, headers) { return this.#send('GET', url, headers); }
    async post(url, headers, body) { return this.#send('POST', url, headers, body); }
    async put(url, headers, body) { return this.#send('PUT', url, headers, body); }
    async delete(url, headers, body) { return this.#send('DELETE', url, headers, body); }
    async patch(url, headers, body) { return this.#send('PATCH', url, headers, body); }
  }
  provide('Client', Client);

  // --- Settings: what the user chose, or else the extension's own default ---
  const defaultOf = (entry) => {
    const list = entry.listPreference;
    if (list) return list.entryValues?.[Math.max(0, list.valueIndex ?? 0)] ?? '';
    if (entry.multiSelectListPreference) return entry.multiSelectListPreference.values ?? [];
    if (entry.editTextPreference) return entry.editTextPreference.value ?? '';
    return (entry.checkBoxPreference ?? entry.switchPreferenceCompat)?.value ?? null;
  };
  let defaults = null;
  const readDefaults = () => {
    defaults = {}; // also while reading, should the extension ask meanwhile
    try {
      // works from the constructor as well, before there is an extension
      const blank = Object.create(extensionClass.prototype);
      for (const entry of blank.getSourcePreferences()) defaults[entry.key] = defaultOf(entry);
    } catch { /* has none */ }
  };
  class SharedPreferences {
    get(key) {
      const chosen = options[String(key)];
      if (chosen !== undefined) return chosen;
      if (!defaults) readDefaults();
      return defaults[key] ?? null;
    }
    getString(key, otherwise) {
      const value = stored[String(key)];
      return typeof value === 'string' ? value : otherwise;
    }
    setString(key, value) {
      stored[String(key)] = String(value);
      send({ type: 'store', key: String(key), value: String(value) });
    }
  }
  provide('SharedPreferences', SharedPreferences);

  // --- Codes ---
  provide('cryptoHandler', (text, iv, key, encrypt) => C.handler(String(text), String(iv), String(key), Boolean(encrypt)));
  provide('encryptAESCryptoJS', (text, password) => C.encryptWithPassword(String(text), String(password)));
  provide('decryptAESCryptoJS', (text, password) => {
    const plain = C.decryptWithPassword(String(text), String(password));
    if (plain === null) throw new TypeError('decryptAESCryptoJS failed');
    return plain;
  });

  // Dean Edwards' packer: eval(function(p,a,c,k,e,d){...}('code',base,count,'words'.split('|')...
  const unpack = (code) => {
    const match = /}\s*\(\s*'((?:[^'\\]|\\.)*)'\s*,\s*(\d+|\[\])\s*,\s*\d+\s*,\s*'((?:[^'\\]|\\.)*)'\.split\('\|'\)/s.exec(code);
    if (!match) return '';
    const words = match[3].split('|');
    const base = match[2] === '[]' ? 62 : Number(match[2]);
    const digits = '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ';
    const number = (word) => [...word].reduce((sum, digit) => sum * base + digits.indexOf(digit), 0);
    return match[1].replace(/\\(['\\])/g, '$1').replace(/\b\w+\b/g, (word) => words[number(word)] || word);
  };
  provide('unpackJs', (code) => unpack(String(code)));
  provide('unpackJsAndCombine', (code) => String(code).split(/(?=eval\(function\(p,a,c,k,e)/).map(unpack).filter(Boolean).join(' '));

  // --- Dates: parseDates(texts, format, locale) gives milliseconds since 1970, as text ---
  const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
  const UNITS = { second: 1e3, sec: 1e3, minute: 6e4, min: 6e4, hour: 36e5, hr: 36e5, day: 864e5, week: 6048e5, month: 2592e6, year: 31536e6 };
  function relative(text) {
    const lower = text.toLowerCase().trim();
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    if (/^(just now|now)$/.test(lower)) return Date.now();
    if (lower.startsWith('today')) return today.getTime();
    if (lower.startsWith('yesterday')) return today.getTime() - UNITS.day;
    const ago = /(\d+|an?|one)\s*(second|sec|minute|min|hour|hr|day|week|month|year)s?\s*ago/.exec(lower);
    if (ago) return Date.now() - (/^\d+$/.test(ago[1]) ? Number(ago[1]) : 1) * UNITS[ago[2]];
    return null;
  }
  function byFormat(text, format) {
    const fields = [];
    let pattern = '';
    const tokens = /'([^']*)'|y{2,4}|M{1,4}|d{1,2}|H{1,2}|h{1,2}|m{1,2}|s{1,2}|S+|a|E+|Z+|./g;
    for (const [token, literal] of String(format).matchAll(tokens)) {
      if (literal !== undefined) { pattern += literal.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); continue; }
      const kind = token[0];
      if (kind === 'y') { pattern += token.length === 2 ? '(\\d{2})' : '(\\d{4})'; fields.push('y'); }
      else if (kind === 'M') { pattern += token.length >= 3 ? '([^\\s\\d.,]+)\\.?' : '(\\d{1,2})'; fields.push(token.length >= 3 ? 'mon' : 'M'); }
      else if (kind === 'd') { pattern += '(\\d{1,2})(?:st|nd|rd|th)?'; fields.push('d'); }
      else if ('Hhms'.includes(kind)) { pattern += '(\\d{1,2})'; fields.push(kind); }
      else if (kind === 'S') { pattern += '\\d+'; }
      else if (kind === 'a') { pattern += '([AaPp]\\.?[Mm]\\.?)'; fields.push('a'); }
      else if (kind === 'E') { pattern += '[^\\s\\d,]+'; }
      else if (kind === 'Z') { pattern += '[+-]?\\d{2}:?\\d{2}|Z'; }
      else if (/\s/.test(token)) { pattern += '\\s*'; }
      else { pattern += token.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
    }
    const match = new RegExp(`^\\s*${pattern}\\s*$`, 'i').exec(text);
    if (!match) return null;
    const value = { y: new Date().getFullYear(), M: 1, d: 1, H: 0, m: 0, s: 0 };
    let pm = null;
    fields.forEach((field, i) => {
      const part = match[i + 1];
      if (field === 'mon') value.M = MONTHS.findIndex((m) => part.toLowerCase().startsWith(m)) + 1;
      else if (field === 'a') pm = /^p/i.test(part);
      else if (field === 'h') value.H = Number(part);
      else value[field] = Number(part);
    });
    if (String(value.y).length <= 2) value.y += 2000;
    if (pm !== null) value.H = (value.H % 12) + (pm ? 12 : 0);
    if (value.M < 1) return null;
    const date = new Date(value.y, value.M - 1, value.d, value.H, value.m, value.s);
    return Number.isNaN(date.getTime()) ? null : date.getTime();
  }
  provide('parseDates', (values, format) => Array.from(values ?? [], (given) => {
    const text = String(given ?? '');
    const found = relative(text) ?? byFormat(text, format ?? '') ?? (Number.isNaN(Date.parse(text)) ? null : Date.parse(text));
    return found === null ? '0' : String(found);
  }));

  // --- Functions of Mangayomi that TempestRead does not have ---
  for (const name of ['evaluateJavascriptViaWebview', 'createHlsProxyUrl', 'deobfuscateJsPassword', 'decryptAESGCM',
    'parseEpub', 'parseEpubChapter', 'sibnetExtractor', 'myTvExtractor', 'okruExtractor', 'voeExtractor', 'vidBomExtractor',
    'streamlareExtractor', 'sendVidExtractor', 'yourUploadExtractor', 'gogoCdnExtractor', 'doodExtractor',
    'streamTapeExtractor', 'mp4UploadExtractor', 'streamWishExtractor', 'filemoonExtractor', 'quarkVideosExtractor',
    'ucVideosExtractor', 'quarkFilesExtractor', 'ucFilesExtractor']) {
    provide(name, () => { throw new Error(`${name} is not supported by TempestRead`); });
  }

  const missing = (name) => { throw new Error(`${name} not implemented`); };
  provide('MProvider', class MProvider {
    get source() { return source; }
    get supportsLatest() { return true; }
    getHeaders() { missing('getHeaders'); }
    async getPopular() { missing('getPopular'); }
    async getLatestUpdates() { missing('getLatestUpdates'); }
    async search() { missing('search'); }
    async getDetail() { missing('getDetail'); }
    async getPageList() { missing('getPageList'); }
    async getVideoList() { missing('getVideoList'); }
    async getDanmaku() { return []; }
    async getHtmlContent() { missing('getHtmlContent'); }
    async cleanHtmlContent() { missing('cleanHtmlContent'); }
    getFilterList() { return []; }
    getSourcePreferences() { return []; }
  });

  // --- Messages from TempestRead's page ---
  const plain = (value) => {
    const json = JSON.stringify(value);
    return json === undefined ? null : JSON.parse(json);
  };
  const errorText = (problem) => String(problem?.message ?? problem) || 'Unknown error';

  async function call(id, name, values) {
    try {
      if (!extensionClass) throw new Error('The extension is not loaded');
      extension ??= new extensionClass();
      const member = extension[name];
      if (name === 'search' && (!Array.isArray(values[2]) || !values[2].length)) {
        // As in Mangayomi: without chosen filters, a search gets the source's own filters as they start
        values = [values[0] ?? '', values[1] ?? 1, (() => { try { return plain(extension.getFilterList()) ?? []; } catch { return []; } })()];
      }
      const result = await (typeof member === 'function' ? member.apply(extension, values) : member);
      send({ type: 'done', id, result: plain(result) });
    } catch (problem) {
      if (problem?.stack) send({ type: 'log', level: 'error', text: String(problem.stack).slice(0, 4000) });
      send({ type: 'done', id, error: errorText(problem) });
    }
  }

  function load(message) {
    source = message.source ?? {};
    options = message.options ?? {};
    stored = message.stored ?? {};
    try {
      // The class is a declaration of the script; asking for it at the end of the same eval finds it.
      extensionClass = (0, eval)(`${message.code}\n;DefaultExtension`);
      if (typeof extensionClass !== 'function') throw new Error('The script has no DefaultExtension');
      send({ type: 'loaded' });
    } catch (problem) {
      send({ type: 'loaded', error: errorText(problem) });
    }
  }

  addEventListener('message', (event) => {
    if (event.source !== host) return;
    const message = event.data;
    if (!message || typeof message !== 'object') return;
    if (message.type === 'ping') send({ type: 'pong', at: message.at });
    else if (message.type === 'load' && !extensionClass) load(message);
    else if (message.type === 'call') call(message.id, String(message.method), Array.isArray(message.args) ? message.args : []);
    else if (message.type === 'answer') {
      const found = waiting.get(message.id);
      if (!found) return;
      waiting.delete(message.id);
      if (message.error) found.reject(new Error(message.error)); else found.resolve(message.result);
    }
  });
  send({ type: 'ready' });
})();
