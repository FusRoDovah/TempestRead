// MD5 and AES-CBC without waiting: Mangayomi extensions call cryptoHandler and decryptAESCryptoJS
// as plain functions, so the browser's own (asynchronous) crypto does not fit. runner.js takes these
// functions and removes the global name again.
self.TempestCrypto = (() => {
  'use strict';

  // --- MD5 ---
  const SHIFTS = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21];
  const TABLE = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 2 ** 32) >>> 0);

  function md5(bytes) {
    const length = bytes.length;
    const total = (((length + 8) >> 6) + 1) * 64;
    const data = new Uint8Array(total);
    data.set(bytes);
    data[length] = 0x80;
    const view = new DataView(data.buffer);
    view.setUint32(total - 8, (length * 8) >>> 0, true);
    view.setUint32(total - 4, Math.floor(length / 0x20000000), true);
    let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
    const words = new Uint32Array(16);
    for (let block = 0; block < total; block += 64) {
      for (let i = 0; i < 16; i++) words[i] = view.getUint32(block + i * 4, true);
      let a = a0, b = b0, c = c0, d = d0;
      for (let i = 0; i < 64; i++) {
        let f, g;
        if (i < 16) { f = (b & c) | (~b & d); g = i; }
        else if (i < 32) { f = (d & b) | (~d & c); g = (5 * i + 1) % 16; }
        else if (i < 48) { f = b ^ c ^ d; g = (3 * i + 5) % 16; }
        else { f = c ^ (b | ~d); g = (7 * i) % 16; }
        const shift = SHIFTS[(i >> 4) * 4 + (i % 4)];
        const sum = (a + f + TABLE[i] + words[g]) >>> 0;
        a = d; d = c; c = b;
        b = (b + ((sum << shift) | (sum >>> (32 - shift)))) >>> 0;
      }
      a0 = (a0 + a) >>> 0; b0 = (b0 + b) >>> 0; c0 = (c0 + c) >>> 0; d0 = (d0 + d) >>> 0;
    }
    const out = new Uint8Array(16);
    const outView = new DataView(out.buffer);
    [a0, b0, c0, d0].forEach((word, i) => outView.setUint32(i * 4, word, true));
    return out;
  }

  // --- AES ---
  const SBOX = new Uint8Array(256);
  const INVERSE = new Uint8Array(256);
  const times = (a, b) => {
    let result = 0;
    while (b) {
      if (b & 1) result ^= a;
      a = (a << 1) ^ (a & 0x80 ? 0x11b : 0);
      b >>= 1;
    }
    return result;
  };
  {
    // The S-box from the multiplicative inverse in GF(2^8) and the affine map.
    const inverse = new Uint8Array(256);
    for (let a = 1; a < 256; a++) for (let b = 1; b < 256; b++) if (times(a, b) === 1) { inverse[a] = b; break; }
    const rotate = (x, n) => ((x << n) | (x >> (8 - n))) & 0xff;
    for (let a = 0; a < 256; a++) {
      const x = inverse[a];
      const value = x ^ rotate(x, 1) ^ rotate(x, 2) ^ rotate(x, 3) ^ rotate(x, 4) ^ 0x63;
      SBOX[a] = value;
      INVERSE[value] = a;
    }
  }

  function expand(key) {
    const words = key.length / 4;
    const rounds = words + 6;
    const out = new Uint8Array(16 * (rounds + 1));
    out.set(key);
    let rcon = 1;
    for (let i = words; i < 4 * (rounds + 1); i++) {
      let t = out.slice((i - 1) * 4, i * 4);
      if (i % words === 0) {
        t = Uint8Array.of(SBOX[t[1]] ^ rcon, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]);
        rcon = times(rcon, 2);
      } else if (words > 6 && i % words === 4) {
        t = t.map((b) => SBOX[b]);
      }
      for (let j = 0; j < 4; j++) out[i * 4 + j] = out[(i - words) * 4 + j] ^ t[j];
    }
    return { schedule: out, rounds };
  }

  const addKey = (s, schedule, round) => { for (let i = 0; i < 16; i++) s[i] ^= schedule[round * 16 + i]; };
  const shift = (s, inverse) => {
    const copy = s.slice();
    for (let row = 1; row < 4; row++)
      for (let col = 0; col < 4; col++) s[((inverse ? col + row : col - row + 4) % 4) * 4 + row] = copy[col * 4 + row];
  };
  const mix = (s, factors) => {
    for (let col = 0; col < 4; col++) {
      const c = s.slice(col * 4, col * 4 + 4);
      for (let row = 0; row < 4; row++) {
        s[col * 4 + row] = times(c[0], factors[(4 - row) % 4]) ^ times(c[1], factors[(5 - row) % 4])
          ^ times(c[2], factors[(6 - row) % 4]) ^ times(c[3], factors[(7 - row) % 4]);
      }
    }
  };

  function encryptBlock(block, { schedule, rounds }) {
    const s = block.slice();
    addKey(s, schedule, 0);
    for (let round = 1; round <= rounds; round++) {
      for (let i = 0; i < 16; i++) s[i] = SBOX[s[i]];
      shift(s, false);
      if (round < rounds) mix(s, [2, 3, 1, 1]);
      addKey(s, schedule, round);
    }
    return s;
  }

  function decryptBlock(block, { schedule, rounds }) {
    const s = block.slice();
    addKey(s, schedule, rounds);
    for (let round = rounds - 1; round >= 0; round--) {
      shift(s, true);
      for (let i = 0; i < 16; i++) s[i] = INVERSE[s[i]];
      addKey(s, schedule, round);
      if (round > 0) mix(s, [14, 11, 13, 9]);
    }
    return s;
  }

  /** AES-CBC with PKCS#7 padding. null for a wrong key or IV size, or broken padding. */
  function aesCbc(data, key, iv, encrypting) {
    if (![16, 24, 32].includes(key.length) || iv.length !== 16) return null;
    const keys = expand(key);
    let last = iv;
    if (encrypting) {
      const pad = 16 - (data.length % 16);
      const plain = new Uint8Array(data.length + pad).fill(pad);
      plain.set(data);
      const out = new Uint8Array(plain.length);
      for (let at = 0; at < plain.length; at += 16) {
        const block = plain.slice(at, at + 16).map((b, i) => b ^ last[i]);
        last = encryptBlock(block, keys);
        out.set(last, at);
      }
      return out;
    }
    if (!data.length || data.length % 16) return null;
    const out = new Uint8Array(data.length);
    for (let at = 0; at < data.length; at += 16) {
      const block = data.slice(at, at + 16);
      out.set(decryptBlock(block, keys).map((b, i) => b ^ last[i]), at);
      last = block;
    }
    const pad = out[out.length - 1];
    if (pad < 1 || pad > 16 || out.subarray(out.length - pad).some((b) => b !== pad)) return null;
    return out.slice(0, out.length - pad);
  }

  // --- Text ---
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  const utf8 = (text) => encoder.encode(text);
  const fromUtf8 = (bytes) => decoder.decode(bytes);
  const toBase64 = (bytes) => {
    let text = '';
    for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768));
    return btoa(text);
  };
  const fromBase64 = (text) => {
    try {
      return Uint8Array.from(atob(text.replace(/\s+/g, '')), (c) => c.charCodeAt(0));
    } catch {
      return null;
    }
  };

  /** OpenSSL's EVP_BytesToKey with MD5: the way CryptoJS turns a password into a key and IV. */
  function derive(password, salt) {
    let result = new Uint8Array(0);
    let last = new Uint8Array(0);
    while (result.length < 48) {
      const input = new Uint8Array(last.length + password.length + salt.length);
      input.set(last);
      input.set(password, last.length);
      input.set(salt, last.length + password.length);
      last = md5(input);
      const grown = new Uint8Array(result.length + 16);
      grown.set(result);
      grown.set(last, result.length);
      result = grown;
    }
    return { key: result.slice(0, 32), iv: result.slice(32, 48) };
  }

  const SALTED = utf8('Salted__');

  function encryptWithPassword(text, password) {
    const salt = crypto.getRandomValues(new Uint8Array(8));
    const { key, iv } = derive(utf8(password), salt);
    const body = aesCbc(utf8(text), key, iv, true);
    const out = new Uint8Array(16 + body.length);
    out.set(SALTED);
    out.set(salt, 8);
    out.set(body, 16);
    return toBase64(out);
  }

  function decryptWithPassword(text, password) {
    const data = fromBase64(text);
    if (!data || data.length < 16 || SALTED.some((b, i) => data[i] !== b)) return null;
    const { key, iv } = derive(utf8(password), data.slice(8, 16));
    const plain = aesCbc(data.slice(16), key, iv, false);
    return plain ? fromUtf8(plain) : null;
  }

  /** cryptoHandler of Mangayomi: key and IV are the UTF-8 bytes of the texts; encrypted text is Base64. */
  function handler(text, iv, key, encrypting) {
    if (encrypting) {
      const out = aesCbc(utf8(text), utf8(key), utf8(iv), true);
      return out ? toBase64(out) : text;
    }
    const data = fromBase64(text);
    const plain = data && aesCbc(data, utf8(key), utf8(iv), false);
    return plain ? fromUtf8(plain) : text; // as in Mangayomi: unchanged if it fails
  }

  const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  return { md5, aesCbc, handler, encryptWithPassword, decryptWithPassword, hex, utf8 };
})();
