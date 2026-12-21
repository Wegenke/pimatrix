/**
 * General-purpose poller: fetch a URL that returns JSON, read one field, and report it
 * when it changes. What to DO with the value is up to the caller (see server.js).
 *
 * `field` can be nested with dots, e.g. "bitcoin.usd" or "current.temperature_2m".
 * Uses a short timeout so a slow or hung endpoint can't stack up requests.
 */
export function readField(data, field) {
  if (!field) return data;
  return String(field).split('.').reduce((obj, key) => (obj == null ? undefined : obj[key]), data);
}

export async function pollURL(url, field, lastValue, onChange, timeoutMs = 5000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(url, { signal: controller.signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const value = readField(await response.json(), field);
    if (value === undefined) {
      console.error(`poll: field "${field}" not found in response from ${url}`);
      return lastValue;
    }
    if (value !== lastValue) onChange(value);
    return value;
  } catch (error) {
    console.error('poll: fetch failed:', error.message);
    return lastValue;
  } finally {
    clearTimeout(timer);
  }
}
