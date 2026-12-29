import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type MarkdownIt from 'markdown-it'

export interface WikiRef {
  url: string
  title: string
}

export interface WikiGraph {
  validUrls: Set<string>
  titles: Map<string, string>
  outLinks: Map<string, WikiRef[]>
  backlinks: Map<string, WikiRef[]>
}

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const DOCS_ROOT = path.resolve(__dirname, '../..')
const EXCLUDE_DIRS = new Set(['assets', 'node_modules', '.vitepress', 'diagrams', 'core', 'guides', 'catalogs'])
const EXCLUDE_FILES = new Set([
  'PROGRESS.md',
  'CONTRIBUTING.md',
  'RUNTIME_BLOCKERS.md',
  'README.md',
])

function canonicalize(raw: string): string {
  let u = raw.split(/[?#]/)[0]
  if (!u.startsWith('/')) u = '/' + u
  u = u.replace(/\.md$/i, '').replace(/\.html$/i, '')
  if (u === '/index') return '/'
  if (u.endsWith('/index')) u = u.slice(0, -'index'.length)
  return u
}

function resolveMdHref(rawHref: string, fromRelPath: string): string | null {
  if (!rawHref) return null
  if (/^(?:https?:|mailto:|tel:|javascript:|#)/i.test(rawHref)) return null
  const clean = rawHref.split(/[?#]/)[0]
  if (!clean) return null
  // Ignore raw static assets (dump.cs, JSON, BSON, Lua, SVG, PRTS archives)
  if (clean.includes('assets/') || /\.(svg|png|jpe?g|gif|webp|cs|json|lua|py|txt)$/i.test(clean)) {
    return null
  }
  if (!clean.endsWith('.md') && !clean.endsWith('/') && !clean.startsWith('/')) {
    return null
  }
  const fromDir = path.posix.dirname('/' + fromRelPath.replace(/\\/g, '/'))
  const joined = clean.startsWith('/') ? clean : path.posix.normalize(path.posix.join(fromDir, clean))
  if (joined.includes('assets/')) return null
  return canonicalize(joined)
}

function collectMarkdownFiles(dir: string, relBase = ''): string[] {
  const results: string[] = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (EXCLUDE_DIRS.has(entry.name)) continue
    const full = path.join(dir, entry.name)
    const rel = relBase ? `${relBase}/${entry.name}` : entry.name
    if (entry.isDirectory()) {
      results.push(...collectMarkdownFiles(full, rel))
    } else if (entry.isFile() && entry.name.endsWith('.md') && !EXCLUDE_FILES.has(rel)) {
      results.push(rel)
    }
  }
  return results
}

function extractTitle(content: string, fallbackUrl: string): string {
  const m = content.match(/^#\s+(.+)$/m)
  if (m) return m[1].replace(/`([^`]+)`/g, '$1').trim()
  return fallbackUrl === '/' ? '首页' : path.posix.basename(fallbackUrl)
}

function extractMdLinks(content: string): string[] {
  const links: string[] = []
  // Strip fenced code blocks before scanning
  const stripped = content.replace(/```[\s\S]*?```/g, '')
  const re = /(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g
  let m: RegExpExecArray | null
  while ((m = re.exec(stripped)) !== null) {
    links.push(m[1])
  }
  return links
}

export function buildWikiGraph(): WikiGraph {
  const files = collectMarkdownFiles(DOCS_ROOT)
  const validUrls = new Set<string>()
  const titles = new Map<string, string>()
  const rawContents = new Map<string, { rel: string; url: string; content: string }>()

  for (const rel of files) {
    const url = canonicalize('/' + rel)
    const content = fs.readFileSync(path.join(DOCS_ROOT, rel), 'utf-8')
    validUrls.add(url)
    titles.set(url, extractTitle(content, url))
    rawContents.set(url, { rel, url, content })
  }

  const outMap = new Map<string, Set<string>>()
  const inMap = new Map<string, Set<string>>()
  for (const url of validUrls) {
    outMap.set(url, new Set())
    inMap.set(url, new Set())
  }

  for (const { rel, url, content } of rawContents.values()) {
    for (const rawHref of extractMdLinks(content)) {
      const target = resolveMdHref(rawHref, rel)
      if (!target || target === url) continue
      if (validUrls.has(target)) {
        outMap.get(url)!.add(target)
        inMap.get(target)!.add(url)
      }
    }
  }

  const toRefs = (set: Set<string>): WikiRef[] =>
    Array.from(set)
      .map((u) => ({
        url: u === '/' ? '/' : `${u}.html`,
        title: titles.get(u) ?? u,
      }))
      .sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'))

  const outLinks = new Map<string, WikiRef[]>()
  const backlinks = new Map<string, WikiRef[]>()
  for (const url of validUrls) {
    outLinks.set(url, toRefs(outMap.get(url)!))
    backlinks.set(url, toRefs(inMap.get(url)!))
  }

  return { validUrls, titles, outLinks, backlinks }
}

let cachedGraph: WikiGraph | null = null

export function getWikiGraph(): WikiGraph {
  if (!cachedGraph) cachedGraph = buildWikiGraph()
  return cachedGraph
}

export function refreshWikiGraph(): WikiGraph {
  cachedGraph = buildWikiGraph()
  return cachedGraph
}

export function deadLinksPlugin(md: MarkdownIt) {
  const defaultLinkOpen =
    md.renderer.rules.link_open ||
    ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options))

  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    const token = tokens[idx]
    const hrefIndex = token.attrIndex('href')
    if (hrefIndex >= 0 && token.attrGet('class') !== 'header-anchor') {
      const rawHref = token.attrs?.[hrefIndex]?.[1]
      const relPath: string | undefined = env?.relativePath
      if (rawHref && relPath) {
        const graph = getWikiGraph()
        const fromUrl = canonicalize('/' + relPath)
        const target = resolveMdHref(rawHref, relPath)
        if (target && target !== fromUrl && !graph.validUrls.has(target)) {
          const existing = token.attrGet('class')
          token.attrSet('class', existing ? `${existing} dead-link` : 'dead-link')
          token.attrSet('title', `页面尚未创建：${target}`)
        }
      }
    }
    return defaultLinkOpen(tokens, idx, options, env, self)
  }
}

export function getPageRefs(relativePath: string): { wikiLinks: WikiRef[]; backlinks: WikiRef[] } {
  const graph = getWikiGraph()
  const url = canonicalize('/' + relativePath)
  return {
    wikiLinks: graph.outLinks.get(url) ?? [],
    backlinks: graph.backlinks.get(url) ?? [],
  }
}
