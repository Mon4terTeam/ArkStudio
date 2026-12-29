<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vitepress'
import { buildHighlightRegex } from '../../search-tokenizer'

const route = useRoute()

const activeQuery = ref('')
const totalHits = ref(0)
const currentIndex = ref(0)

let hitElements: HTMLElement[] = []
let pendingQuery = ''
let pendingHash = ''
let settleTimer: ReturnType<typeof setTimeout> | null = null

const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG', 'TEXTAREA', 'INPUT', 'BUTTON', 'MARK'])

function clearHighlights() {
  for (const mark of hitElements) {
    const parent = mark.parentNode
    if (!parent) continue
    const text = document.createTextNode(mark.textContent || '')
    parent.replaceChild(text, mark)
    parent.normalize()
  }
  hitElements = []
  totalHits.value = 0
  currentIndex.value = 0
  activeQuery.value = ''
}

function revealIfCollapsed(el: HTMLElement) {
  const techSec = el.closest<HTMLElement>('.wiki-tech-section')
  if (techSec && !techSec.classList.contains('is-open')) {
    techSec.classList.add('is-open')
    const btn = techSec.querySelector<HTMLButtonElement>('button[data-wiki-toggle="section"]')
    if (btn) btn.textContent = '收起本节'
  }
}

function focusHit(idx: number) {
  if (!hitElements.length) return
  const wrapped = ((idx % hitElements.length) + hitElements.length) % hitElements.length
  hitElements.forEach((el, i) => el.classList.toggle('is-current', i === wrapped))
  currentIndex.value = wrapped + 1
  const target = hitElements[wrapped]
  revealIfCollapsed(target)
  target.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

function findFirstHitInHashSection(hash: string): number {
  if (!hash || !hitElements.length) return 0
  const id = decodeURIComponent(hash.replace(/^#/, ''))
  const heading = document.getElementById(id)
  if (!heading) return 0

  // Find heading level (h1-h6) to delimit section end
  const m = heading.tagName.match(/^H([1-6])$/i)
  const level = m ? Number(m[1]) : 6
  let endHeading: Element | null = null
  let cur: Element | null = heading.nextElementSibling
  while (cur) {
    const hm = cur.tagName.match(/^H([1-6])$/i)
    if (hm && Number(hm[1]) <= level) {
      endHeading = cur
      break
    }
    cur = cur.nextElementSibling
  }

  for (let i = 0; i < hitElements.length; i++) {
    const mark = hitElements[i]
    const afterStart =
      heading.contains(mark) ||
      Boolean(heading.compareDocumentPosition(mark) & Node.DOCUMENT_POSITION_FOLLOWING)
    if (!afterStart) continue
    if (endHeading) {
      const beforeEnd = Boolean(
        mark.compareDocumentPosition(endHeading) & Node.DOCUMENT_POSITION_FOLLOWING
      )
      if (!beforeEnd) continue
    }
    return i
  }
  return 0
}

function applyHighlights(query: string, hash: string) {
  clearHighlights()
  const cleaned = query.trim()
  if (!cleaned) return
  const regex = buildHighlightRegex(cleaned)
  if (!regex) return

  const docRoot = document.querySelector<HTMLElement>('.vp-doc')
  if (!docRoot) return

  const walker = document.createTreeWalker(docRoot, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT
      let p = node.parentElement
      while (p && p !== docRoot) {
        if (SKIP_TAGS.has(p.tagName)) return NodeFilter.FILTER_REJECT
        if (p.classList.contains('wiki-tech-collapsed-bar')) return NodeFilter.FILTER_REJECT
        if (p.classList.contains('header-anchor')) return NodeFilter.FILTER_REJECT
        p = p.parentElement
      }
      return NodeFilter.FILTER_ACCEPT
    },
  })

  const textNodes: Text[] = []
  let node: Node | null
  while ((node = walker.nextNode())) {
    textNodes.push(node as Text)
  }

  const created: HTMLElement[] = []
  for (const tNode of textNodes) {
    const val = tNode.nodeValue || ''
    regex.lastIndex = 0
    if (!regex.test(val)) continue
    regex.lastIndex = 0

    const frag = document.createDocumentFragment()
    let lastIdx = 0
    let m: RegExpExecArray | null
    while ((m = regex.exec(val)) !== null) {
      if (m[0].length === 0) {
        regex.lastIndex++
        continue
      }
      if (m.index > lastIdx) {
        frag.appendChild(document.createTextNode(val.slice(lastIdx, m.index)))
      }
      const mark = document.createElement('mark')
      mark.className = 'wiki-body-hit'
      mark.textContent = m[0]
      frag.appendChild(mark)
      created.push(mark)
      lastIdx = m.index + m[0].length
    }
    if (lastIdx < val.length) {
      frag.appendChild(document.createTextNode(val.slice(lastIdx)))
    }
    tNode.parentNode?.replaceChild(frag, tNode)
  }

  if (!created.length) return
  hitElements = created
  totalHits.value = created.length
  activeQuery.value = cleaned

  const startIdx = findFirstHitInHashSection(hash)
  focusHit(startIdx)
}

function scheduleHighlight(query: string, hash: string) {
  if (settleTimer) clearTimeout(settleTimer)
  settleTimer = setTimeout(async () => {
    await nextTick()
    applyHighlights(query, hash || window.location.hash)
  }, 120)
}

function onSearchNavigate(e: Event) {
  const detail = (e as CustomEvent<{ query?: string; id?: string }>).detail
  const q = detail?.query?.trim() || ''
  if (!q) return
  const hashIdx = (detail?.id || '').indexOf('#')
  const hash = hashIdx >= 0 ? (detail?.id || '').slice(hashIdx) : ''
  pendingQuery = q
  pendingHash = hash
  // If staying on the same page (only hash changes), route.path watcher won't fire
  scheduleHighlight(q, hash)
}

function onKeyDown(e: KeyboardEvent) {
  if (!totalHits.value) return
  if (e.key === 'Escape') {
    clearHighlights()
  }
}

watch(
  () => route.path,
  () => {
    if (pendingQuery) {
      const q = pendingQuery
      const h = pendingHash
      pendingQuery = ''
      pendingHash = ''
      scheduleHighlight(q, h)
    } else if (totalHits.value) {
      clearHighlights()
    }
  }
)

onMounted(() => {
  window.addEventListener('wiki:search-navigate', onSearchNavigate)
  window.addEventListener('keydown', onKeyDown)
})

onBeforeUnmount(() => {
  window.removeEventListener('wiki:search-navigate', onSearchNavigate)
  window.removeEventListener('keydown', onKeyDown)
  if (settleTimer) clearTimeout(settleTimer)
  clearHighlights()
})
</script>

<template>
  <Teleport to="body">
    <div v-if="totalHits > 0" class="wiki-search-bar" role="status" aria-live="polite">
      <span class="wiki-search-bar-label">
        「{{ activeQuery }}」 <strong>{{ currentIndex }}</strong> / {{ totalHits }}
      </span>
      <button type="button" class="wiki-search-bar-btn" title="上一个匹配" @click="focusHit(currentIndex - 2)">
        ↑
      </button>
      <button type="button" class="wiki-search-bar-btn" title="下一个匹配" @click="focusHit(currentIndex)">
        ↓
      </button>
      <button type="button" class="wiki-search-bar-btn" title="清除高亮 (Esc)" @click="clearHighlights">
        ×
      </button>
    </div>
  </Teleport>
</template>

<style scoped>
.wiki-search-bar {
  position: fixed;
  right: 22px;
  bottom: 22px;
  z-index: 60;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg);
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.14);
  font-size: 13px;
  color: var(--vp-c-text-1);
}

.wiki-search-bar-label {
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-right: 4px;
}

.wiki-search-bar-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg-soft);
  color: var(--vp-c-text-1);
  font-size: 13px;
  cursor: pointer;
  line-height: 1;
}

.wiki-search-bar-btn:hover {
  border-color: var(--vp-c-brand-1);
  color: var(--vp-c-brand-1);
}
</style>
