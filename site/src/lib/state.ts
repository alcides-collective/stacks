// The one rule for a claim's state on a day. The Python tool has the same rule; tests/states.json holds the
// cases both must pass. Dates are plain YYYY-MM-DD strings, which compare correctly as text.
export type State = 'valid' | 'unchecked' | 'not_yet_checked' | 'history' | 'pending';

export function claimState(checked: string, validUntil: string, on: string, history = false): State {
  if (history) return 'history';
  if (on < checked) return 'not_yet_checked';
  return on <= validUntil ? 'valid' : 'unchecked';
}

const DAY = 86400000;
export const toDate = (s: string) => new Date(s + 'T00:00:00Z');
export const days = (a: string, b: string) => Math.round((toDate(b).getTime() - toDate(a).getTime()) / DAY);
export const addDays = (s: string, n: number) => new Date(toDate(s).getTime() + n * DAY).toISOString().slice(0, 10);
export const isDay = (s: unknown): s is string =>
  typeof s === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(s) && !Number.isNaN(toDate(s).getTime());

/** How much of its validity a claim has used up on a day: 0 on the day it was checked, 1 from valid-until on. */
export function age(checked: string, validUntil: string, on: string): number {
  const span = days(checked, validUntil);
  if (span <= 0) return on > validUntil ? 1 : 0;
  return Math.min(1, Math.max(0, days(checked, on) / span));
}

export function today(): string {
  // STACKS_TODAY pins the day in tests; otherwise the server's calendar day in STACKS_TZ (default UTC)
  if (process.env.STACKS_TODAY && isDay(process.env.STACKS_TODAY)) return process.env.STACKS_TODAY;
  const tz = process.env.STACKS_TZ || 'UTC';
  return new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function human(s: string): string {
  if (!isDay(s)) return s;
  const [y, m, d] = s.split('-').map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}
