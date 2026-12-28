// Streaming SHA-256 for file integrity. Keep one partial 64-byte block between updates.
const roundConstants = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotateRight(word, bits) {
  return (word >>> bits) | (word << (32 - bits));
}

export class Sha256 {
  #hash = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  #words = new Uint32Array(64);
  #block = new Uint8Array(64);
  #bytes = 0;

  #compress(view, offset) {
    const words = this.#words;
    for (let i = 0; i < 16; i++) words[i] = view.getUint32(offset + i * 4);
    for (let i = 16; i < 64; i++) {
      const x = words[i - 15], y = words[i - 2];
      const s0 = rotateRight(x, 7) ^ rotateRight(x, 18) ^ (x >>> 3);
      const s1 = rotateRight(y, 17) ^ rotateRight(y, 19) ^ (y >>> 10);
      words[i] = words[i - 16] + s0 + words[i - 7] + s1;
    }
    let [a, b, c, d, e, f, g, h] = this.#hash;
    for (let i = 0; i < 64; i++) {
      const sum1 = rotateRight(e, 6) ^ rotateRight(e, 11) ^ rotateRight(e, 25);
      const choose = (e & f) ^ (~e & g);
      const t1 = h + sum1 + choose + roundConstants[i] + words[i];
      const sum0 = rotateRight(a, 2) ^ rotateRight(a, 13) ^ rotateRight(a, 22);
      const majority = (a & b) ^ (a & c) ^ (b & c);
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + sum0 + majority) >>> 0;
    }
    this.#hash[0] += a; this.#hash[1] += b; this.#hash[2] += c; this.#hash[3] += d;
    this.#hash[4] += e; this.#hash[5] += f; this.#hash[6] += g; this.#hash[7] += h;
  }

  update(bytes) {
    const used = this.#bytes % 64;
    this.#bytes += bytes.length;
    let offset = 0;
    if (used) {
      offset = Math.min(64 - used, bytes.length);
      this.#block.set(bytes.subarray(0, offset), used);
      if (used + offset < 64) return;
      this.#compress(new DataView(this.#block.buffer), 0);
    }
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    while (offset + 64 <= bytes.length) {
      this.#compress(view, offset);
      offset += 64;
    }
    this.#block.set(bytes.subarray(offset));
  }

  finishHex() {
    const used = this.#bytes % 64;
    const tail = new Uint8Array(used < 56 ? 64 : 128);
    tail.set(this.#block.subarray(0, used));
    tail[used] = 0x80;
    const view = new DataView(tail.buffer);
    view.setBigUint64(tail.length - 8, BigInt(this.#bytes) * 8n);
    for (let offset = 0; offset < tail.length; offset += 64) this.#compress(view, offset);
    return Array.from(this.#hash, word => word.toString(16).padStart(8, "0")).join("");
  }
}
