export interface HighlightSegment {
  text: string;
  match: boolean;
}

const MAX_HIGHLIGHT_TERMS = 8;

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Safely splits plain text into highlighted and non-highlighted segments
 * for rendering with Vue `<mark>` using pure escaped text nodes.
 */
export function splitHighlightSegments(text: string, query: string): HighlightSegment[] {
  if (!text) return [];
  const trimmed = (query || '').trim();
  if (!trimmed) return [{ text, match: false }];

  const rawTerms = trimmed
    .split(/[\s,，、；;]+/)
    .map((t) => t.trim())
    .filter((t) => t.length > 0);

  if (rawTerms.length === 0) {
    return [{ text, match: false }];
  }

  // Deduplicate case-insensitively and sort longest-first so longer phrases match before substrings
  const seen = new Set<string>();
  const uniqueTerms: string[] = [];
  for (const term of rawTerms) {
    const key = term.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      uniqueTerms.push(term);
      if (uniqueTerms.length >= MAX_HIGHLIGHT_TERMS) break;
    }
  }
  uniqueTerms.sort((a, b) => b.length - a.length);

  const pattern = new RegExp(`(${uniqueTerms.map(escapeRegExp).join('|')})`, 'gi');
  const parts = text.split(pattern);
  const segments: HighlightSegment[] = [];

  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    if (!part) continue;
    // Odd indices in String.prototype.split with a single capturing group are matched tokens
    segments.push({ text: part, match: i % 2 === 1 });
  }

  return segments.length > 0 ? segments : [{ text, match: false }];
}
