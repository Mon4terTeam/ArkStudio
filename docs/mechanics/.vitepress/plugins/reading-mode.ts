import type MarkdownIt from 'markdown-it'

const TECH_SECTION_RE =
  /(?:参考源码索引|关键客户端函数与符号索引|关联\s*ActionNode\s*源码索引|参考数据来源索引|字段偏移|底层数据布局|数据布局、|数据结构、|底层枚举、|枚举、字段偏移|枚举与数据结构|枚举与字段偏移|枚举定义与参考源码|核心枚举与关键结构偏移|关键数据布局)/

// Atomic address / offset / line-number / TypeDefIndex / dump.cs locator unit (inside rendered inline HTML)
// Excludes 8-digit hex constants (bitmasks like 0x80000000 or FP raw values like 0x08888890)
const HEX_RVA_OR_OFFSET = '(?:\\+0x[0-9A-Fa-f]{1,4}|0x[0-9A-Fa-f]{5,7}|0x[0-9A-Fa-f]{1,3})(?![0-9A-Fa-f_])'
const LINE_LOC = 'L\\d{4,7}(?:[-–—~]L?\\d{4,7})?'
const CODE_TAG = (inner: string) => `<code>${inner}<\\/code>`

const ATOM_LOC = [
  // <code>0x6702F0</code> or <code>+0x58</code> or <code>0x40 / 0x44</code>
  CODE_TAG(`(?:(?:RVA\\s*[:=]?\\s*|偏移\\s*)?${HEX_RVA_OR_OFFSET}(?:\\s*[/,、~–-]\\s*(?:\\+?0x[0-9A-Fa-f]{1,7}))*)`),
  // <code>L389475</code> or <code>dump.cs:L386836</code> or <code>L100-L200</code>
  CODE_TAG(`(?:dump\\.cs\\s*[:：]?\\s*)?${LINE_LOC}`),
  // <code>TypeDefIndex: 11736</code>
  CODE_TAG(`TypeDefIndex\\s*[:：]?\\s*\\d+`),
  // <code>Slot 150</code>
  CODE_TAG(`Slot\\s+\\d+`),
  // <a ...>dump.cs...</a> optionally followed by line ref
  `<a\\b[^>]*>[^<]*dump\\.cs[^<]*<\\/a>(?:\\s*${CODE_TAG(LINE_LOC)}|\\s*${LINE_LOC})?`,
  // Plain text forms: RVA 0x6702F0, 偏移 +0x58, TypeDefIndex: 11736, Slot 150, L389475
  `(?:RVA\\s*[:=]?\\s*|偏移\\s*[:：]?\\s*)?${CODE_TAG(HEX_RVA_OR_OFFSET)}`,
  `(?:RVA\\s*[:=]?\\s*|偏移\\s*[:：]?\\s*)${HEX_RVA_OR_OFFSET}`,
  `TypeDefIndex\\s*[:：]?\\s*\\d+`,
  `Slot\\s+\\d+`,
  `\\b${LINE_LOC}\\b`,
].join('|')

// Separator between locator items
const LOC_SEP = '(?:\\s*(?:,|，|、|/|·|;|；|与|及|:|：)\\s*|\\s+)'

// 1. Entire parenthetical consists purely of locator atoms (plus optional short labels like 偏移/行号/RVA/x64)
const PURE_LOC_PAREN_RE = new RegExp(
  `([（(])\\s*(?:(?:偏移|RVA|行号|字段偏移|入口|基线|约|共)?\\s*(?:${ATOM_LOC})(?:${LOC_SEP}(?:偏移|RVA|行号|字段偏移|入口|x64)?\\s*(?:${ATOM_LOC}))*\\s*)([）)])`,
  'g'
)

// 2. Trailing locator sub-clause inside a mixed parenthetical: e.g. （<code>Foo.Bar</code>，<code>0x6702F0</code>）
const TRAILING_LOC_CLAUSE_RE = new RegExp(
  `((?:\\s*[,，、;；:：]\\s*|\\s+)(?:(?:偏移|RVA|行号|字段偏移)\\s*[:：]?\\s*)?(?:${ATOM_LOC})(?:${LOC_SEP}(?:${ATOM_LOC}))*)(?=\\s*[）)])`,
  'g'
)

// 3. Leading locator sub-clause inside a mixed parenthetical: e.g. （<code>L563690</code>，实现 <code>IAlwaysTrigger</code>）
const LEADING_LOC_CLAUSE_RE = new RegExp(
  `([（(]\\s*)((?:(?:偏移|RVA|行号|字段偏移)\\s*[:：]?\\s*)?(?:${ATOM_LOC})(?:${LOC_SEP}(?:${ATOM_LOC}))*(?:\\s*[,，、;；:：]\\s*))`,
  'g'
)

// 4. Bare inline `<code>0x6702F0</code>` right after a method/class code token:
//    e.g. `<code>BattleController.OnTick</code> <code>0x6702F0</code>`
const ADJACENT_RVA_RE = new RegExp(
  `(<\\/code>)(\\s*${CODE_TAG('0x[0-9A-Fa-f]{5,7}(?![0-9A-Fa-f_])')})`,
  'g'
)

// 5. Trailing RVA or +0x offset inside a symbol <code> tag:
//    e.g. `<code>OnFixedUpdate 0x95B5B0</code>` or `<code>BObject +0x26</code>`
const INNER_CODE_LOC_RE =
  /(<code>[^<]+?)(\s+(?:\+0x[0-9A-Fa-f]{1,4}|0x[0-9A-Fa-f]{5,7})(?![0-9A-Fa-f_]))(<\/code>)/g

// 6. Leading `+0x10` offset badge immediately before a field <code> tag:
//    e.g. `<code>+0x10</code> <code>killedEnemiesCnt</code>`
const LEADING_OFFSET_CODE_RE =
  /(<code>\+0x[0-9A-Fa-f]{1,4}<\/code>\s*)(?=<code>)/g

function wrapCodeMeta(html: string): string {
  // Fast exit if no hex / line / dump / TypeDefIndex / Slot hint exists
  if (!/(?:0x[0-9A-Fa-f]|L\d{4}|dump\.cs|TypeDefIndex|Slot\s+\d)/i.test(html)) {
    return html
  }

  let out = html

  // Step 1: Pure locator parentheticals -> wrap entire (...)
  out = out.replace(PURE_LOC_PAREN_RE, (full) => {
    if (full.includes('wiki-code-meta')) return full
    return `<span class="wiki-code-meta">${full}</span>`
  })

  // Step 2: Leading locator clause inside remaining mixed parentheticals
  out = out.replace(LEADING_LOC_CLAUSE_RE, (full, open: string, clause: string) => {
    if (clause.includes('wiki-code-meta')) return full
    return `${open}<span class="wiki-code-meta">${clause}</span>`
  })

  // Step 3: Trailing locator clause inside remaining mixed parentheticals
  out = out.replace(TRAILING_LOC_CLAUSE_RE, (full, clause: string) => {
    if (clause.includes('wiki-code-meta')) return full
    return `<span class="wiki-code-meta">${clause}</span>`
  })

  // Step 4: Adjacent bare 5-7 digit RVA right after a symbol <code>
  out = out.replace(ADJACENT_RVA_RE, (full, closeTag: string, rvaPart: string) => {
    if (rvaPart.includes('wiki-code-meta')) return full
    return `${closeTag}<span class="wiki-code-meta">${rvaPart}</span>`
  })

  // Step 5: Trailing RVA or +0x offset inside a symbol <code> tag
  out = out.replace(INNER_CODE_LOC_RE, (full, head: string, loc: string, closeTag: string) => {
    if (head.includes('wiki-code-meta')) return full
    return `${head}<span class="wiki-code-meta">${loc}</span>${closeTag}`
  })

  // Step 6: Leading +0x offset badge before field name
  out = out.replace(LEADING_OFFSET_CODE_RE, (full) => {
    if (full.includes('wiki-code-meta')) return full
    return `<span class="wiki-code-meta">${full}</span>`
  })

  return out
}

export function readingModePlugin(md: MarkdownIt): void {
  // 1. Block-level rule: wrap technical appendix H2 bodies into collapsible containers
  md.core.ruler.push('wiki_tech_sections', (state) => {
    const tokens = state.tokens
    const out: typeof tokens = []
    let inTechSection = false

    const closeTechSection = () => {
      if (!inTechSection) return
      const closeTok = new state.Token('html_block', '', 0)
      closeTok.content = '</div></div>\n'
      out.push(closeTok)
      inTechSection = false
    }

    for (let i = 0; i < tokens.length; i++) {
      const tok = tokens[i]
      if (tok.type === 'heading_open' && tok.tag === 'h2') {
        closeTechSection()
        const inlineTok = tokens[i + 1]
        const closeHeadingTok = tokens[i + 2]
        const headingText = inlineTok?.content ?? ''

        out.push(tok)
        if (inlineTok) out.push(inlineTok)
        if (closeHeadingTok) out.push(closeHeadingTok)
        i += 2

        if (TECH_SECTION_RE.test(headingText)) {
          const openTok = new state.Token('html_block', '', 0)
          openTok.content =
            '<div class="wiki-tech-section">' +
            '<div class="wiki-tech-collapsed-bar">' +
            '<span class="wiki-tech-hint">底层字段偏移 / 枚举 / 源码索引（当前「机制视图」已折叠）</span>' +
            '<span class="wiki-tech-actions">' +
            '<button type="button" class="wiki-tech-btn" data-wiki-toggle="section">展开本节</button>' +
            '<button type="button" class="wiki-tech-btn wiki-tech-btn-primary" data-wiki-toggle="source">切至源码视图</button>' +
            '</span>' +
            '</div>' +
            '<div class="wiki-tech-content">\n'
          out.push(openTok)
          inTechSection = true
        }
        continue
      }

      // Close before trailing thematic breaks followed by non-tech H2, or just let next H2/EOF close it
      out.push(tok)
    }

    closeTechSection()
    state.tokens = out
  })

  // 2. Inline-level rule: wrap parenthetical RVA / offset / line-number / TypeDefIndex locators
  const origRenderInline = md.renderer.renderInline.bind(md.renderer)
  md.renderer.renderInline = function (tokens, options, env) {
    const html = origRenderInline(tokens, options, env)
    // Skip interactive lookup catalog pages or empty output
    const relPath: string = env?.relativePath ?? ''
    if (!html || relPath === 'ID_LOOKUP.md' || relPath === 'LONGTAIL_CATALOG.md' || relPath === 'status/action-nodes-catalog.md') {
      return html
    }
    return wrapCodeMeta(html)
  }
}
