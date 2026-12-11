<script setup lang="ts">
/**
 * 文档预览：优先还原原版版式，拿不到原始文件才退回纯文本。
 *
 * 三种模式：
 * - pdf：pdf.js 逐页渲染到 canvas，再按文本项的坐标叠一层高亮，所见即原版；
 * - docx：docx-preview 直接渲染成带分页的 HTML，字体、表格、图片都保留；
 * - text：TXT / MD 以及旧版本上传（没落盘原始文件）的文档，
 *   把 doc_chunks 拼回来按段翻页——这类文档本来也没有版式可还原。
 *
 * 引用跳转：PDF 的「页」和检索分块不是一回事（一块 500 字可能横跨两页），
 * 所以拿引用片段的原文在正文里搜出真正落在第几页，而不是直接用 chunk_index。
 */
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.mjs?url'
import { renderAsync } from 'docx-preview'
import {
  fetchDocumentBlob,
  getDocumentContent,
  type DocumentContent,
  type DocumentItem,
} from '@/api/documents'

// worker 交给 Vite 打包成独立文件：主线程只负责画，解析在 worker 里跑，
// 大 PDF 打开时界面不会卡住。
pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

// pdf.js 对中文 PDF 需要 cMap 与标准字体，放在 public/pdfjs 下随站点一起发布
const CMAP_URL = '/pdfjs/cmaps/'
const STANDARD_FONT_URL = '/pdfjs/standard_fonts/'

type Mode = 'pdf' | 'docx' | 'text'

interface PdfTextItem {
  str: string
  transform: number[]
  width: number
}

interface HighlightRect {
  left: number
  top: number
  width: number
  height: number
}

const props = defineProps<{
  doc: DocumentItem
  /** 引用定位：命中的分块序号（文本模式直接用，精确） */
  initialChunk?: number
  /**
   * 引用定位：片段原文。PDF 用它在当前页内画高亮，DOCX 用它在 DOM 里找位置。
   * 不再用它去猜页码——页码由 initialPage 直接给。
   */
  initialSnippet?: string
  /**
   * 引用定位：切片起点所在页（1-based，只有 PDF 有）。
   * 后端分块时记录了 page_no，这里直接跳，不再靠片段文本反查页码。
   */
  initialPage?: number | null
}>()

const emit = defineEmits<{ (e: 'close'): void }>()

const ZOOM_MIN = 0.5
const ZOOM_MAX = 2
const ZOOM_STEP = 0.1

const loading = ref(false)
const errorText = ref('')
const mode = ref<Mode>('text')

const page = ref(0)
const pageCount = ref(0)
const pageInput = ref(1)
const zoom = ref(1)

const searchOpen = ref(false)
const searchInput = ref('')
const searchTerm = ref('')
/** 命中位置：pdf/docx 是页序号，text 是分块序号 */
const hitPages = ref<number[]>([])
const docxHits = ref(0)

const content = ref<DocumentContent | null>(null)
const rects = ref<HighlightRect[]>([])

const bodyRef = ref<HTMLElement | null>(null)
const paperRef = ref<HTMLElement | null>(null)
const canvasEl = ref<HTMLCanvasElement | null>(null)
const docxHost = ref<HTMLElement | null>(null)

const pdfDoc = shallowRef<pdfjsLib.PDFDocumentProxy | null>(null)
/**
 * 加载任务才是「能销毁」的那一层：pdf.js v6 的 PDFDocumentProxy 没有 destroy()，
 * 要释放 worker 必须走 loadingTask.destroy()。
 */
let pdfTask: pdfjsLib.PDFDocumentLoadingTask | null = null
const docxPages = ref<HTMLElement[]>([])
/**
 * 引用片段：定位到页后仍要保留，用来画高亮。
 * 页码不再由它反查——后端分块时记录了 page_no，这里只负责在本页内标出片段。
 */
let pendingSnippet = ''
/** 渲染并发保护：连续翻页/缩放时只认最后一次 */
let renderToken = 0
let searchTimer: number | undefined

const ext = computed(() => {
  const parts = props.doc.filename.split('.')
  return (parts.length > 1 ? (parts[parts.length - 1] ?? '') : '').toLowerCase()
})

const chunks = computed(() => content.value?.chunks ?? [])
const currentChunk = computed(() => chunks.value[page.value] ?? null)

const hitLabel = computed(() => {
  if (!searchTerm.value) return ''
  if (mode.value === 'text') {
    return hitPages.value.length ? `${hitPages.value.length} 段命中` : '无结果'
  }
  if (mode.value === 'docx') return docxHits.value ? `${docxHits.value} 处命中` : '无结果'
  return hitPages.value.length ? `${hitPages.value.length} 页命中` : '无结果'
})

const pagerUnit = computed(() => (mode.value === 'text' ? '段' : '页'))

/** 文本模式：先转义再高亮，避免上传文档里的标签被当 HTML 执行 */
const renderedText = computed(() => {
  const chunk = currentChunk.value
  if (!chunk) return ''
  const safe = escapeHtml(chunk.content)
  const term = searchTerm.value.trim()
  if (!term) return safe
  const pattern = new RegExp(escapeRegExp(escapeHtml(term)), 'gi')
  return safe.replace(pattern, (match) => `<mark class="pv-hit">${match}</mark>`)
})

// ---------- 通用小工具 ----------

function escapeHtml(text: string): string {
  const map: Record<string, string> = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }
  return text.replace(/[&<>"']/g, (ch) => map[ch] ?? ch)
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** 去空白后比较：PDF 抽出来的文本常常在词之间塞换行，直接比会匹配不上 */
function normalize(text: string): string {
  // 只留可见字符。PDF 里常把空格编码成 \x01 之类的控制符（pypdf 提取出来的
  // 切片内容里全是 \u0001），而 pdf.js 可能给出普通空格，两边对不齐就永远匹配不上。
  return text.replace(/[\s\u0000-\u001f\u007f]+/g, '')
}

function clampPage(index: number): number {
  if (pageCount.value <= 0) return 0
  return Math.min(Math.max(index, 0), pageCount.value - 1)
}

function rectStyle(rect: HighlightRect): Record<string, string> {
  return {
    left: `${rect.left}px`,
    top: `${rect.top}px`,
    width: `${rect.width}px`,
    height: `${rect.height}px`,
  }
}

// ---------- 加载 ----------

function reset() {
  loading.value = true
  errorText.value = ''
  rects.value = []
  hitPages.value = []
  docxHits.value = 0
  searchInput.value = ''
  searchTerm.value = ''
  pendingSnippet = ''
  zoom.value = 1
  page.value = 0
  pageInput.value = 1
  pageCount.value = 0
  content.value = null
  docxPages.value = []
  pageTextCache.clear()
  void pdfTask?.destroy()
  pdfTask = null
  pdfDoc.value = null
  if (docxHost.value) docxHost.value.innerHTML = ''
}

async function load() {
  reset()
  try {
    if (props.doc.source_available && ext.value === 'pdf') {
      await loadPdf()
    } else if (props.doc.source_available && ext.value === 'docx') {
      await loadDocx()
    } else {
      await loadText()
    }
  } catch (err) {
    // 原版渲染失败（文件损坏、浏览器不支持某些特性）就退回文本预览，
    // 不能让右栏白屏——文本预览至少还能看到内容
    console.warn('原版预览失败，退回文本预览', err)
    try {
      await loadText()
    } catch {
      errorText.value = '这篇文档暂时无法预览'
    }
  } finally {
    loading.value = false
  }
}

async function loadText() {
  const data = await getDocumentContent(props.doc.id, true)
  content.value = data
  mode.value = 'text'
  pageCount.value = data.chunks.length
  const target = props.initialChunk ?? 0
  page.value = clampPage(target)
  if (!data.chunks.length) {
    errorText.value =
      data.status === 'processing'
        ? '文档正在解析，稍后再看'
        : data.status === 'failed'
          ? '解析失败，无法预览'
          : '这篇文档没有可预览的内容'
  }
}

// ---------- PDF ----------

const pageTextCache = new Map<number, string>()

/** 取某页的纯文本（小写、去空白），搜索用 */
async function getPageText(pageNumber: number): Promise<string> {
  const cached = pageTextCache.get(pageNumber)
  if (cached !== undefined) return cached
  const pdf = pdfDoc.value
  if (!pdf) return ''
  const pageProxy = await pdf.getPage(pageNumber)
  const textContent = await pageProxy.getTextContent()
  const text = normalize(
    textContent.items
      .map((item) => (item as { str?: string }).str ?? '')
      .join(''),
  ).toLowerCase()
  pageTextCache.set(pageNumber, text)
  return text
}

/** 引用给的起始页（1-based）→ 内部页下标；没给就从头开始 */
function startPageIndex(): number {
  const target = props.initialPage
  if (target == null || target < 1) return 0
  return clampPage(target - 1)
}

async function loadPdf() {
  const blob = await fetchDocumentBlob(props.doc.id)
  const data = new Uint8Array(await blob.arrayBuffer())
  pdfTask = pdfjsLib.getDocument({
    data,
    cMapUrl: CMAP_URL,
    cMapPacked: true,
    standardFontDataUrl: STANDARD_FONT_URL,
  })
  const pdf = await pdfTask.promise

  pdfDoc.value = pdf
  mode.value = 'pdf'
  pageCount.value = pdf.numPages

  // 页码由后端分块时记录的 page_no 直接给出，不再拿片段文本去全文里搜。
  // 片段只负责在当前页里画高亮，所以要在首次渲染前就位。
  pendingSnippet = props.initialSnippet ?? ''
  page.value = startPageIndex()

  await nextTick()
  await renderPdf()
}

async function renderPdf() {
  const pdf = pdfDoc.value
  const canvas = canvasEl.value
  if (!pdf || !canvas) return

  const token = ++renderToken
  const pageProxy = await pdf.getPage(page.value + 1)
  if (token !== renderToken) return

  // 100% 表示「页宽刚好填满面板」，这样窄栏里也不会一打开就要横向滚动
  const base = pageProxy.getViewport({ scale: 1 })
  const hostWidth = (paperRef.value?.parentElement?.clientWidth ?? 560) - 40
  const fit = Math.max(0.2, hostWidth / base.width)
  const cssViewport = pageProxy.getViewport({ scale: fit * zoom.value })
  // 高分屏按 DPR 放大画布，否则文字会糊
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const renderViewport = pageProxy.getViewport({ scale: fit * zoom.value * dpr })

  canvas.width = Math.floor(renderViewport.width)
  canvas.height = Math.floor(renderViewport.height)
  canvas.style.width = `${Math.floor(cssViewport.width)}px`
  canvas.style.height = `${Math.floor(cssViewport.height)}px`

  await pageProxy.render({ canvas, viewport: renderViewport }).promise
  if (token !== renderToken) return

  await updateRects(pageProxy, cssViewport)
}

/** 按文本项坐标算高亮矩形：pdf.js 只给文字位置，高亮要自己叠 */
async function updateRects(
  pageProxy: pdfjsLib.PDFPageProxy,
  viewport: pdfjsLib.PageViewport,
) {
  const term = searchTerm.value.trim().toLowerCase()
  if (!term && !pendingSnippet) {
    rects.value = []
    return
  }

  const textContent = await pageProxy.getTextContent()
  const items = textContent.items.filter(
    (item) => typeof (item as { str?: unknown }).str === 'string',
  ) as unknown as PdfTextItem[]

  // 引用片段：页码已经由后端 page_no 定准了，这里只需要在本页里找出片段覆盖的 item。
  // 片段可能跨页，本页只含其中一段，所以从长到短试前缀，命中多少标多少。
  const snippetHits = new Set<number>()
  if (!term && pendingSnippet) {
    const normalized = items.map((item) => normalize(item.str))
    const joined = normalized.join('')
    const full = normalize(pendingSnippet)
    const target =
      [full.slice(0, 80), full.slice(0, 40), full.slice(0, 20)].find(
        (probe) => probe.length >= 4 && joined.includes(probe),
      ) ?? ''
    const at = target ? joined.indexOf(target) : -1
    if (at >= 0) {
      let cursor = 0
      items.forEach((_, index) => {
        const length = (normalized[index] ?? '').length
        if (cursor + length > at && cursor < at + target.length) {
          snippetHits.add(index)
        }
        cursor += length
      })
    }
  }

  const output: HighlightRect[] = []
  items.forEach((item, index) => {
    const matched = term ? item.str.toLowerCase().includes(term) : snippetHits.has(index)
    if (!matched) return
    // transform 把 PDF 坐标系（左下原点、y 向上）换到画布坐标系
    const tx = pdfjsLib.Util.transform(viewport.transform, item.transform)
    const height = Math.hypot(tx[2] ?? 0, tx[3] ?? 0)
    output.push({
      left: tx[4] ?? 0,
      top: (tx[5] ?? 0) - height,
      width: Math.max(item.width * viewport.scale, 4),
      height: height * 1.18,
    })
  })
  rects.value = output
}

// ---------- DOCX ----------

async function loadDocx() {
  const blob = await fetchDocumentBlob(props.doc.id)
  mode.value = 'docx'
  await nextTick()

  const host = docxHost.value
  if (!host) return
  host.innerHTML = ''

  await renderAsync(blob, host, undefined, {
    className: 'docx',
    inWrapper: true,
    // breakPages 让分页符真的换页，看起来才像 Word 里的版式
    breakPages: true,
    ignoreWidth: false,
    ignoreHeight: false,
    renderHeaders: true,
    renderFooters: true,
    renderFootnotes: true,
    renderEndnotes: true,
    useBase64URL: true,
  })

  docxPages.value = Array.from(host.querySelectorAll<HTMLElement>('section.docx'))
  pageCount.value = docxPages.value.length || 1
  page.value = 0
  applyDocxZoom()

  if (props.initialSnippet) {
    const count = highlightDocx(props.initialSnippet.slice(0, 40))
    if (count) scrollToFirstMark()
  }
}

/** docx-preview 的页面是固定宽度，缩放只能靠 CSS zoom */
function applyDocxZoom() {
  const host = docxHost.value
  if (!host) return
  host.style.setProperty('zoom', String(zoom.value))
}

/**
 * 在渲染出的 HTML 里做高亮：先拆掉上一次的 <mark>，再逐个文本节点替换。
 * 不能整段 innerHTML 替换——那会把 docx-preview 生成的 DOM 结构毁掉。
 */
function highlightDocx(term: string): number {
  const host = docxHost.value
  if (!host) return 0
  unwrapMarks(host)
  const keyword = term.trim().toLowerCase()
  if (!keyword) return 0

  const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT)
  const textNodes: Text[] = []
  let current = walker.nextNode()
  while (current) {
    textNodes.push(current as Text)
    current = walker.nextNode()
  }

  let count = 0
  for (const node of textNodes) {
    const value = node.nodeValue ?? ''
    const lower = value.toLowerCase()
    let index = lower.indexOf(keyword)
    if (index < 0) continue

    const fragment = document.createDocumentFragment()
    let from = 0
    while (index >= 0) {
      if (index > from) fragment.appendChild(document.createTextNode(value.slice(from, index)))
      const mark = document.createElement('mark')
      mark.className = 'pv-hit'
      mark.textContent = value.slice(index, index + keyword.length)
      fragment.appendChild(mark)
      count += 1
      from = index + keyword.length
      index = lower.indexOf(keyword, from)
    }
    if (from < value.length) fragment.appendChild(document.createTextNode(value.slice(from)))
    node.parentNode?.replaceChild(fragment, node)
  }
  return count
}

function unwrapMarks(root: HTMLElement) {
  root.querySelectorAll('mark.pv-hit').forEach((mark) => {
    const parent = mark.parentNode
    if (!parent) return
    parent.replaceChild(document.createTextNode(mark.textContent ?? ''), mark)
    parent.normalize()
  })
}

function scrollToFirstMark() {
  const mark = docxHost.value?.querySelector('mark.pv-hit')
  mark?.scrollIntoView({ block: 'center', behavior: 'smooth' })
}

function scrollDocxTo(index: number) {
  const target = docxPages.value[index]
  if (!target) return
  target.scrollIntoView({ block: 'start', behavior: 'auto' })
}

// ---------- 交互 ----------

async function refreshCurrent() {
  if (mode.value === 'pdf') await renderPdf()
}

async function runSearch() {
  const term = searchInput.value.trim()
  searchTerm.value = term
  // 手动搜索时清掉引用高亮，避免两套高亮叠在一起
  pendingSnippet = ''
  docxHits.value = 0

  if (!term) {
    hitPages.value = []
    if (mode.value === 'docx') highlightDocx('')
    await refreshCurrent()
    return
  }

  if (mode.value === 'text') {
    const lower = term.toLowerCase()
    hitPages.value = chunks.value
      .filter((chunk) => chunk.content.toLowerCase().includes(lower))
      .map((chunk) => chunk.chunk_index)
    return
  }

  if (mode.value === 'docx') {
    const count = highlightDocx(term)
    docxHits.value = count
    hitPages.value = count ? [page.value] : []
    if (count) scrollToFirstMark()
    return
  }

  const pdf = pdfDoc.value
  if (!pdf) return
  const lower = term.toLowerCase()
  const hits: number[] = []
  for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
    const text = await getPageText(pageNumber)
    if (text.includes(lower)) hits.push(pageNumber - 1)
  }
  hitPages.value = hits

  const next = hits.find((hit) => hit >= page.value) ?? hits[0]
  if (next !== undefined && next !== page.value) page.value = next
  else await renderPdf()
}

function nextHit() {
  if (!hitPages.value.length) return
  if (mode.value === 'docx') {
    const marks = docxHost.value?.querySelectorAll('mark.pv-hit') ?? []
    const first = marks[0] as HTMLElement | undefined
    first?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    return
  }
  const next = hitPages.value.find((hit) => hit > page.value) ?? hitPages.value[0]
  if (next === undefined) return
  if (next === page.value) void refreshCurrent()
  else page.value = next
}

function gotoPage() {
  page.value = clampPage(Number(pageInput.value) - 1)
}

/** 上一页 / 下一页：交给 clampPage 兜边界，首页和末页赋值等于原值，watch 不会白跑 */
function prevPage() {
  page.value = clampPage(page.value - 1)
}

function nextPage() {
  page.value = clampPage(page.value + 1)
}

function zoomIn() {
  zoom.value = Math.min(Number((zoom.value + ZOOM_STEP).toFixed(2)), ZOOM_MAX)
}

function zoomOut() {
  zoom.value = Math.max(Number((zoom.value - ZOOM_STEP).toFixed(2)), ZOOM_MIN)
}

function toggleSearch() {
  searchOpen.value = !searchOpen.value
  if (!searchOpen.value) {
    searchInput.value = ''
    void runSearch()
  }
}

watch(
  () => props.doc.id,
  () => void load(),
  { immediate: true },
)

// 同一篇文档里点另一条引用时，doc.id 没变，得单独响应定位参数变化。
// 换文档时 load() 已经按新参数定位过，这里靠 loading 跳过重复处理。
watch(
  () => [props.initialPage, props.initialChunk, props.initialSnippet] as const,
  ([pageNo, chunkIndex, snippet]) => {
    if (loading.value) return

    if (mode.value === 'pdf') {
      pendingSnippet = snippet ?? ''
      const target = pageNo != null && pageNo >= 1 ? clampPage(pageNo - 1) : page.value
      // 页码相同也要重绘：换的是要高亮的片段
      if (target === page.value) void renderPdf()
      else page.value = target
      return
    }

    if (mode.value === 'docx') {
      const count = snippet ? highlightDocx(snippet.slice(0, 40)) : 0
      if (count) scrollToFirstMark()
      return
    }

    // 文本模式：按分块序号翻段（数据直给，不存在猜错）
    if (chunkIndex != null) page.value = clampPage(chunkIndex)
  },
)

watch(page, async (value) => {
  pageInput.value = value + 1
  if (mode.value === 'pdf') {
    await renderPdf()
    bodyRef.value?.scrollTo({ top: 0 })
  } else if (mode.value === 'docx') {
    scrollDocxTo(value)
  }
})

watch(zoom, async () => {
  if (mode.value === 'pdf') await renderPdf()
  else if (mode.value === 'docx') applyDocxZoom()
})

// 输入即搜，但要防抖：PDF 搜索要遍历所有页，逐字符触发会卡
watch(searchInput, () => {
  window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void runSearch(), 350)
})

onBeforeUnmount(() => {
  window.clearTimeout(searchTimer)
  renderToken += 1
  void pdfTask?.destroy()
  pdfTask = null
  pdfDoc.value = null
})
</script>

<template>
  <div class="doc-preview">
    <div class="pv-bar">
      <button
        class="icon"
        type="button"
        :class="{ on: searchOpen }"
        title="在文档中查找"
        @click="toggleSearch"
      >
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
          <circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="1.7" />
          <path d="M16 16l4 4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
        </svg>
      </button>

      <template v-if="searchOpen">
        <input
          v-model="searchInput"
          class="pv-search"
          type="search"
          placeholder="查找内容"
          @keydown.enter.prevent="nextHit"
        />
        <span v-if="searchTerm" class="pv-hits" @click="nextHit">{{ hitLabel }}</span>
      </template>

      <span class="pv-mode">{{ mode === 'pdf' ? 'PDF 原版' : mode === 'docx' ? 'Word 原版' : '文本预览' }}</span>

      <div class="pv-zoom">
        <button class="icon" type="button" title="缩小" @click="zoomOut">−</button>
        <span class="pv-pct">{{ Math.round(zoom * 100) }}%</span>
        <button class="icon" type="button" title="放大" @click="zoomIn">+</button>
      </div>

      <div class="pv-pager">
        <input v-model.number="pageInput" class="pv-page-input" type="number" min="1" @change="gotoPage" />
        <span class="pv-total">/ {{ pageCount || 0 }} {{ pagerUnit }}</span>
      </div>

      <button class="icon" type="button" title="关闭预览" @click="emit('close')">
        <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
          <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
        </svg>
      </button>
    </div>

    <div ref="bodyRef" v-loading="loading" class="pv-body">
      <div v-if="errorText" class="pv-empty">
        <p>{{ errorText }}</p>
        <p v-if="content?.error_msg" class="pv-empty-sub">{{ content.error_msg }}</p>
      </div>

      <!-- PDF：canvas 打底，高亮按文字坐标叠在上面 -->
      <div v-show="mode === 'pdf'" ref="paperRef" class="pv-sheet">
        <canvas ref="canvasEl" class="pv-canvas-el" />
        <div class="pv-layer">
          <span v-for="(rect, index) in rects" :key="index" class="pv-rect" :style="rectStyle(rect)" />
        </div>
      </div>

      <!-- DOCX：docx-preview 渲染出的分页 HTML -->
      <div v-show="mode === 'docx'" ref="docxHost" class="pv-docx" />

      <!-- 文本：无原始文件时的兜底 -->
      <article
        v-if="mode === 'text' && !errorText"
        class="pv-sheet pv-text-page"
        :style="{ fontSize: `${15 * zoom}px` }"
      >
        <div class="pv-text-head">
          <span class="pv-file">{{ props.doc.filename }}</span>
          <span class="pv-kb">{{ props.doc.kb_name }}</span>
        </div>
        <div class="pv-text" v-html="renderedText" />
        <div class="pv-text-foot">
          第 {{ page + 1 }} / {{ chunks.length }} 段 · 共 {{ content?.char_count ?? 0 }} 字
        </div>
      </article>
    </div>

    <!-- 翻页按钮浮在内容区两侧：不占布局、不随滚动跑 -->
    <button
      class="pv-arrow left"
      type="button"
      title="上一页"
      :disabled="page <= 0"
      @click="prevPage"
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
        <path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
    </button>

    <button
      class="pv-arrow right"
      type="button"
      title="下一页"
      :disabled="page >= pageCount - 1"
      @click="nextPage"
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
        <path d="M9 5l7 7-7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
      </svg>
    </button>
  </div>
</template>

<style scoped>
.doc-preview {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: #fff;
}

/* ---------- 工具栏 ---------- */
.pv-bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 9px 12px;
  border-bottom: 1px solid #f0f3f8;
}

.icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: #6b7791;
  font-size: 15px;
  cursor: pointer;
  transition: background-color 0.15s, color 0.15s;
}

.icon:hover {
  background: #eef2f9;
  color: #16326b;
}

.icon.on {
  background: #e8f0ff;
  color: #2f6fe4;
}

.pv-search {
  width: 126px;
  height: 28px;
  padding: 0 9px;
  border: 1px solid #dfe5f0;
  border-radius: 7px;
  font-size: 12px;
  outline: none;
}

.pv-search:focus {
  border-color: #9dbcf5;
}

.pv-hits {
  font-size: 11px;
  color: #2f6fe4;
  white-space: nowrap;
  cursor: pointer;
}

.pv-mode {
  padding: 1px 8px;
  border-radius: 999px;
  background: #f2f5fa;
  font-size: 11px;
  color: #6b7791;
  white-space: nowrap;
}

.pv-zoom {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-left: auto;
}

.pv-pct {
  min-width: 36px;
  text-align: center;
  font-size: 12px;
  color: #4a5568;
}

.pv-pager {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 4px;
}

/* 左右翻页按钮：浮在内容区两侧边缘，垂直居中 */
.pv-arrow {
  position: absolute;
  /* 工具栏约 47px 高，补掉一半，视觉上才落在内容区正中 */
  top: calc(50% + 24px);
  transform: translateY(-50%);
  z-index: 6;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 56px;
  padding: 0;
  border: 1px solid #e2e8f3;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.94);
  color: #5b6780;
  cursor: pointer;
  box-shadow: 0 2px 10px rgba(22, 50, 107, 0.1);
  transition: background-color 0.15s, color 0.15s, border-color 0.15s, opacity 0.15s;
}

.pv-arrow.left {
  left: 14px;
}

.pv-arrow.right {
  /* 右侧要避开滚动条，留宽一点 */
  right: 16px;
}

.pv-arrow:hover:not(:disabled) {
  background: #fff;
  border-color: #bcd0f0;
  color: #16326b;
}

/* 到首/末页时隐藏而不是变灰：阅读界面里常驻的半透明控件很碍眼 */
.pv-arrow:disabled {
  opacity: 0;
  pointer-events: none;
}

.pv-page-input {
  width: 42px;
  height: 26px;
  padding: 0 4px;
  border: 1px solid #dfe5f0;
  border-radius: 6px;
  font-size: 12px;
  text-align: center;
  color: #33405c;
  outline: none;
  -moz-appearance: textfield;
}

.pv-page-input::-webkit-outer-spin-button,
.pv-page-input::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}

.pv-page-input:focus {
  border-color: #9dbcf5;
}

.pv-total {
  font-size: 12px;
  color: #8a94a6;
  white-space: nowrap;
}

/* ---------- 画布区 ---------- */
.pv-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 18px;
  background: #eef1f5;
}

.pv-body::-webkit-scrollbar {
  width: 8px;
  height: 8px;
}

.pv-body::-webkit-scrollbar-thumb {
  background: #cfd7e4;
  border-radius: 4px;
}

.pv-sheet {
  position: relative;
  display: block;
  width: fit-content;
  margin: 0 auto;
  background: #fff;
  border-radius: 4px;
  box-shadow: 0 1px 3px rgba(16, 42, 92, 0.12), 0 8px 24px rgba(16, 42, 92, 0.06);
}

.pv-canvas-el {
  display: block;
  border-radius: 4px;
}

.pv-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.pv-rect {
  position: absolute;
  border-radius: 2px;
  background: rgba(255, 214, 10, 0.42);
  mix-blend-mode: multiply;
}

/* ---------- DOCX ---------- */
.pv-docx {
  display: block;
}

.pv-docx :deep(.docx-wrapper) {
  padding: 0;
  background: transparent;
}

.pv-docx :deep(.docx-wrapper > section.docx) {
  margin: 0 auto 16px;
  border-radius: 4px;
  box-shadow: 0 1px 3px rgba(16, 42, 92, 0.12), 0 8px 24px rgba(16, 42, 92, 0.06);
}

.pv-docx :deep(mark.pv-hit) {
  padding: 0 1px;
  border-radius: 2px;
  background: #ffe58f;
  color: inherit;
}

/* ---------- 文本兜底 ---------- */
.pv-text-page {
  max-width: 640px;
  width: auto;
  padding: 2.4em 2.6em 2em;
}

.pv-text-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 0.9em;
  margin-bottom: 1.1em;
  border-bottom: 1px solid #eef1f6;
  font-family: var(--font-sans, system-ui);
}

.pv-file {
  font-size: 0.82em;
  font-weight: 500;
  color: #33405c;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pv-kb {
  flex: none;
  font-size: 0.72em;
  color: #9aa4b6;
}

.pv-text {
  font-family: "Songti SC", "SimSun", Georgia, "Times New Roman", serif;
  line-height: 1.95;
  color: #1f2937;
  white-space: pre-wrap;
  word-break: break-word;
}

.pv-text :deep(mark.pv-hit) {
  padding: 0 2px;
  border-radius: 2px;
  background: #ffe58f;
  color: inherit;
}

.pv-text-foot {
  margin-top: 1.6em;
  padding-top: 0.8em;
  border-top: 1px solid #eef1f6;
  text-align: center;
  font-family: var(--font-sans, system-ui);
  font-size: 0.72em;
  color: #a8b1c2;
}

.pv-empty {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  font-size: 13px;
  color: #8a94a6;
}

.pv-empty-sub {
  font-size: 11.5px;
  color: #a8b1c2;
}
</style>
