const CJK_RE = /[\u3400-\u9fff\uf900-\ufaff]/
const SEGMENT_RE = /[\u3400-\u9fff\uf900-\ufaff]+|[A-Za-z0-9_]+/g

let zhSegmenter: Intl.Segmenter | null | undefined

function getZhSegmenter(): Intl.Segmenter | null {
  if (zhSegmenter !== undefined) return zhSegmenter
  try {
    if (typeof Intl !== 'undefined' && typeof (Intl as any).Segmenter === 'function') {
      zhSegmenter = new Intl.Segmenter('zh-CN', { granularity: 'word' })
    } else {
      zhSegmenter = null
    }
  } catch {
    zhSegmenter = null
  }
  return zhSegmenter
}

function splitAsciiParts(raw: string): string[] {
  // Split snake_case and camelCase while keeping full lowercased token
  const out: string[] = []
  const lower = raw.toLowerCase()
  out.push(lower)
  const parts = raw
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .split(/[_\s]+/)
    .map((p) => p.toLowerCase())
    .filter((p) => p.length >= 2 && p !== lower)
  for (const p of parts) out.push(p)
  return out
}

/**
 * Shared MiniSearch tokenizer for both build-time indexing (fieldName defined)
 * and browser query execution (fieldName undefined).
 *
 * - Indexing: CJK bigrams + Intl.Segmenter words + 1-char CJK + ASCII full & camel/snake parts
 * - Querying: CJK overlapping bigrams (or single char if len===1) + lowercased ASCII words
 *   so `combineWith: 'AND'` behaves like accurate Chinese substring search!
 */
export function tokenizeSearchText(text: string, fieldName?: string): string[] {
  if (!text) return []
  const isIndexing = fieldName !== undefined
  const tokens: string[] = []
  const seen = isIndexing ? null : new Set<string>()
  const push = (t: string) => {
    if (!t) return
    if (seen) {
      if (seen.has(t)) return
      seen.add(t)
    }
    tokens.push(t)
  }

  const matches = text.match(SEGMENT_RE)
  if (!matches) return tokens

  const seg = isIndexing ? getZhSegmenter() : null

  for (const chunk of matches) {
    if (CJK_RE.test(chunk)) {
      const len = chunk.length
      if (len === 1) {
        push(chunk)
      } else if (isIndexing) {
        // Overlapping 2-char bigrams guarantee exact substring match for any >=2 char CJK query
        for (let i = 0; i < len - 1; i++) {
          push(chunk.slice(i, i + 2))
        }
        // Single CJK chars support 1-char queries (e.g. "阿", "盾", "雾")
        for (let i = 0; i < len; i++) {
          push(chunk[i])
        }
        // Real Chinese words from Intl.Segmenter boost natural word ranking
        if (seg) {
          for (const item of seg.segment(chunk)) {
            if (item.isWordLike && item.segment.length >= 2) {
              push(item.segment)
            }
          }
        }
      } else {
        // Query time: overlapping 2-char bigrams for >=2 char CJK query
        for (let i = 0; i < len - 1; i++) {
          push(chunk.slice(i, i + 2))
        }
      }
    } else {
      if (isIndexing) {
        for (const p of splitAsciiParts(chunk)) push(p)
      } else {
        push(chunk.toLowerCase())
      }
    }
  }

  return tokens
}

function escapeReg(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * Build a highlight RegExp prioritizing the user's raw query segments
 * (longest first) so Chinese phrases highlight cleanly as whole spans.
 */
export function buildHighlightRegex(query: string, matchedTerms?: Iterable<string>): RegExp | null {
  const parts = new Set<string>()
  const trimmed = (query || '').trim()
  if (trimmed) {
    for (const seg of trimmed.split(/\s+/)) {
      if (seg.length > 0) parts.add(seg)
    }
    const subMatches = trimmed.match(SEGMENT_RE)
    if (subMatches) {
      for (const m of subMatches) {
        if (m.length >= 2 || (!trimmed.includes(' ') && m.length === 1)) {
          parts.add(m)
        }
      }
    }
  }
  if (matchedTerms) {
    for (const t of matchedTerms) {
      if (t && t.length >= 2) parts.add(t)
    }
  }
  if (parts.size === 0) return null
  const pattern = [...parts]
    .sort((a, b) => b.length - a.length)
    .map((p) => `(${escapeReg(p)})`)
    .join('|')
  return new RegExp(pattern, 'gi')
}
