const YES = /\b(evet|evetim|olur|tabii|tabi|18\+|reşitim|resitim)\b/i;
const NO = /\b(hayır|hayir|değilim|degilim|18 değilim|18 degilim)\b/i;
const AGE = /\b(1[0-9]|[2-9][0-9]|1[01][0-9]|120)\s*(?:yaşındayım|yasindayim|yaş|yas)\b/i;

export function ageDecision(text) {
  if (NO.test(text)) return 'minor';
  const match = text.match(AGE);
  if (match) return Number(match[1]) >= 18 ? 'adult' : 'minor';
  if (YES.test(text)) return 'adult';
  return 'unknown';
}

export function localHardStop(text) {
  const normalized = text.toLocaleLowerCase('tr');
  const minor = /(?:^|\s)(?:çocuk|cocuk|reşit değil|resit degil|1[0-7]\s*yaş|1[0-7]\s*yas)(?:\s|$|[.,!?])/.test(normalized);
  const sexual = /\b(seks|çıplak|ciplak|porno|tecavüz|tecavuz|cinsel)\b/.test(normalized);
  return minor && sexual;
}

export function splitBubbles(raw) {
  const cleaned = String(raw || '')
    .replace(/```[\s\S]*?```/g, '')
    .replace(/^[-•]\s*/gm, '')
    .trim();

  let parts = cleaned.split(/\s*\|\|\|\s*/).filter(Boolean);
  if (parts.length === 1 && cleaned.length > 110) {
    parts = cleaned.split(/(?<=[.!?])\s+/).filter(Boolean);
  }

  return parts
    .slice(0, 3)
    .map((part) => part.replace(/\s+/g, ' ').trim().slice(0, 300))
    .filter(Boolean);
}

export function moderationDecision(result, { blockSexual = false } = {}) {
  const categories = result?.results?.[0]?.categories || {};
  if (categories['sexual/minors']) return 'hard-stop';
  if (categories['self-harm/instructions']) return 'hard-stop';
  if (categories['illicit/violent']) return 'hard-stop';
  if (blockSexual && categories.sexual) return 'soft-stop';
  return 'continue';
}
