/** At most so many calls in so much time for each key. In memory: the website is one process. */
export class Limit {
  readonly #calls: number;
  readonly #ms: number;
  readonly #now: () => number;
  readonly #made = new Map<string, number[]>();

  constructor(calls: number, seconds: number, now: () => number = Date.now) {
    this.#calls = calls;
    this.#ms = seconds * 1000;
    this.#now = now;
  }

  /** False when the key has used up its calls. */
  allows(key: string): boolean {
    const now = this.#now();
    for (const [name, times] of this.#made) {
      if ((times.at(-1) ?? 0) <= now - this.#ms) this.#made.delete(name);
    }
    const recent = (this.#made.get(key) ?? []).filter((time) => time > now - this.#ms);
    const isAllowed = recent.length < this.#calls;
    if (isAllowed) this.#made.set(key, [...recent, now]);
    return isAllowed;
  }
}
