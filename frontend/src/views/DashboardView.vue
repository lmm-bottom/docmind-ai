<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { listKnowledgeBases, type KnowledgeBase } from '@/api/knowledgeBase'
import { listChatSessions, type ChatSession } from '@/api/chat'
import { getQuota, listAuditLogs, type AiCallLog, type Quota } from '@/api/audit'
import { useChatStore } from '@/stores/chat'
import { getRecentSearches } from '@/utils/recentSearches'

const router = useRouter()
const chat = useChatStore()

const loading = ref(true)
const kbs = ref<KnowledgeBase[]>([])
const sessions = ref<ChatSession[]>([])
const quota = ref<Quota | null>(null)
const logs = ref<AiCallLog[]>([])
const searches = ref<string[]>(getRecentSearches())

/** 静态示例：任务看板还没有后端接口，先占位 */
const tasks = [
  { title: '解析产品需求文档', meta: '文档入库', due: '今天' },
  { title: '校验引用来源', meta: '问答质量', due: '今天' },
  { title: '整理知识库目录', meta: '知识库', due: '明天' },
  { title: '补充接口文档', meta: '文档', due: '本周' },
  { title: '清理失效切片', meta: '运维', due: '本周' },
]

const favorites = computed(() => kbs.value.slice(0, 5))
const workspaces = computed(() => kbs.value.slice(0, 6))
const activities = computed(() => sessions.value.slice(0, 5))

/** 近 7 天调用量：从审计日志按天聚合（日志最多取 200 条） */
const trend = computed(() => {
  const today = new Date()
  const days = Array.from({ length: 7 }, (_, idx) => {
    const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - (6 - idx))
    return { label: `${d.getMonth() + 1}/${d.getDate()}`, key: d.toDateString(), count: 0 }
  })
  const index = new Map(days.map((d) => [d.key, d]))
  for (const log of logs.value) {
    const hit = index.get(new Date(log.created_at).toDateString())
    if (hit) hit.count += 1
  }
  return days
})

/** 折线图坐标：宽 300、高 84 的绘图区 */
const chart = computed(() => {
  const W = 300
  const H = 84
  const padY = 8
  const data = trend.value
  const max = Math.max(1, ...data.map((d) => d.count))
  const step = data.length > 1 ? W / (data.length - 1) : W
  const pts = data.map((d, i) => ({
    x: Number((i * step).toFixed(1)),
    y: Number((H - padY - (d.count / max) * (H - padY * 2)).toFixed(1)),
    count: d.count,
    label: d.label,
  }))
  const line = pts.map((p) => `${p.x},${p.y}`).join(' ')
  const area = `M${pts.map((p) => `${p.x},${p.y}`).join(' L')} L${W},${H} L0,${H} Z`
  return { W, H, pts, line, area }
})

/** 今日用量环形图 */
const usage = computed(() => {
  const used = quota.value?.used_today ?? 0
  const total = quota.value?.daily_quota ?? 0
  const ratio = total > 0 ? Math.min(1, used / total) : 0
  const radius = 46
  const circumference = 2 * Math.PI * radius
  return {
    used,
    total,
    remaining: quota.value?.remaining ?? 0,
    percent: `${Math.round(ratio * 100)}%`,
    radius,
    circumference,
    dash: `${(ratio * circumference).toFixed(1)} ${circumference.toFixed(1)}`,
  }
})

function fromNow(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime()
  const minutes = Math.floor(diff / 60000)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.floor(hours / 24)
  if (days < 30) return `${days} 天前`
  return new Date(iso).toLocaleDateString('zh-CN')
}

function openKb(id: number) {
  router.push(`/kb/${id}`)
}

async function openSession(id: number) {
  try {
    await chat.selectSession(id)
  } catch {
    // 会话可能已被删除，仍然跳到问答页让用户自行选择
  }
  router.push('/chat')
}

function openSearch(q: string) {
  router.push({ path: '/kb', query: { q } })
}

onMounted(async () => {
  // 四个请求互不依赖，用 allSettled 避免单个失败拖垮整个看板
  const [kbRes, sessionRes, quotaRes, logRes] = await Promise.allSettled([
    listKnowledgeBases(),
    listChatSessions(),
    getQuota(),
    listAuditLogs({ limit: 200 }),
  ])
  if (kbRes.status === 'fulfilled') kbs.value = kbRes.value
  if (sessionRes.status === 'fulfilled') sessions.value = sessionRes.value
  if (quotaRes.status === 'fulfilled') quota.value = quotaRes.value
  if (logRes.status === 'fulfilled') logs.value = logRes.value
  loading.value = false
})
</script>

<template>
  <div class="dashboard" v-loading="loading">
    <section class="main-col">
      <div class="row-3">
        <article class="card">
          <h2 class="card-title">收藏</h2>
          <ul class="list">
            <li v-for="kb in favorites" :key="kb.id" class="item" @click="openKb(kb.id)">
              <span class="chip chip-blue">{{ kb.name.slice(0, 1) }}</span>
              <div class="item-text">
                <span class="item-title">{{ kb.name }}</span>
                <span class="item-sub">{{ kb.is_public ? '公开知识库' : '私有知识库' }}</span>
              </div>
              <svg class="star" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
                <path
                  d="M12 3.6l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.8-5.2 2.8 1-5.8L3.5 9.8l5.9-.9z"
                  fill="#f0b429"
                />
              </svg>
            </li>
          </ul>
          <p v-if="!favorites.length" class="empty">还没有知识库，去「知识库」新建一个</p>
        </article>

        <article class="card">
          <h2 class="card-title">最近活动</h2>
          <ul class="list">
            <li v-for="s in activities" :key="s.id" class="item" @click="openSession(s.id)">
              <span class="chip chip-soft">
                <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
                  <circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="1.7" />
                  <path d="M12 8v4.3l2.8 1.7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
                </svg>
              </span>
              <div class="item-text">
                <span class="item-title">{{ s.title || '新会话' }}</span>
                <span class="item-sub">{{ fromNow(s.created_at) }}</span>
              </div>
            </li>
          </ul>
          <p v-if="!activities.length" class="empty">还没有对话记录</p>
        </article>

        <article class="card">
          <h2 class="card-title">最近搜索</h2>
          <ul class="list">
            <li v-for="q in searches" :key="q" class="item" @click="openSearch(q)">
              <span class="chip chip-soft">
                <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
                  <circle cx="11" cy="11" r="6" fill="none" stroke="currentColor" stroke-width="1.7" />
                  <path d="M15.5 15.5l3.5 3.5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
                </svg>
              </span>
              <div class="item-text">
                <span class="item-title">搜索 {{ q }}</span>
                <span class="item-sub">点击在知识库中查找</span>
              </div>
            </li>
          </ul>
          <p v-if="!searches.length" class="empty">顶部搜索框用过之后，这里会出现历史记录</p>
        </article>
      </div>

      <div class="row-2">
        <article class="card chart-card">
          <h2 class="card-title">使用统计</h2>
          <div class="chart-body">
            <div class="chart-block">
              <p class="chart-label">近 7 天模型调用次数</p>
              <svg class="line-chart" :viewBox="`0 0 ${chart.W} ${chart.H}`" role="img" aria-label="近 7 天调用趋势">
                <line x1="0" :y1="chart.H - 0.5" :x2="chart.W" :y2="chart.H - 0.5" stroke="#e6eaf2" stroke-width="1" />
                <line x1="0" y1="42" :x2="chart.W" y2="42" stroke="#f1f4fa" stroke-width="1" stroke-dasharray="4 4" />
                <path :d="chart.area" fill="rgba(47,111,228,0.10)" stroke="none" />
                <polyline
                  :points="chart.line"
                  fill="none"
                  stroke="#2f6fe4"
                  stroke-width="2"
                  stroke-linejoin="round"
                  stroke-linecap="round"
                />
                <circle
                  v-for="(p, i) in chart.pts"
                  :key="i"
                  :cx="p.x"
                  :cy="p.y"
                  r="2.6"
                  fill="#fff"
                  stroke="#2f6fe4"
                  stroke-width="2"
                />
              </svg>
              <div class="axis">
                <span v-for="d in trend" :key="d.label">{{ d.label }}</span>
              </div>
            </div>

            <div class="chart-block donut-block">
              <p class="chart-label">今日调用</p>
              <div class="donut-wrap">
                <svg viewBox="0 0 120 120" width="120" height="120" role="img" aria-label="今日调用用量">
                  <circle cx="60" cy="60" :r="usage.radius" fill="none" stroke="#e8eefb" stroke-width="12" />
                  <circle
                    cx="60"
                    cy="60"
                    :r="usage.radius"
                    fill="none"
                    stroke="#2f6fe4"
                    stroke-width="12"
                    stroke-linecap="round"
                    :stroke-dasharray="usage.dash"
                    transform="rotate(-90 60 60)"
                  />
                  <text x="60" y="56" text-anchor="middle" class="donut-num">{{ usage.used }}</text>
                  <text x="60" y="74" text-anchor="middle" class="donut-sub">次</text>
                </svg>
              </div>
              <ul class="legend">
                <li><i class="dot dot-blue" />已用 {{ usage.used }}</li>
                <li><i class="dot dot-soft" />剩余 {{ usage.remaining }}</li>
                <li class="legend-muted">上限 {{ usage.total }}（{{ usage.percent }}）</li>
              </ul>
            </div>
          </div>
        </article>

        <article class="card">
          <h2 class="card-title">工作区</h2>
          <ul class="list">
            <li v-for="kb in workspaces" :key="kb.id" class="item" @click="openKb(kb.id)">
              <span class="chip chip-soft">
                <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
                  <path
                    d="M4 8.5h6l1.6 2H20v7.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18Z"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.6"
                    stroke-linejoin="round"
                  />
                  <path d="M4 8.5V6.5A1.5 1.5 0 0 1 5.5 5H9l1.5 2" fill="none" stroke="currentColor" stroke-width="1.6" />
                </svg>
              </span>
              <div class="item-text">
                <span class="item-title">{{ kb.name }}</span>
                <span class="item-sub">{{ kb.description || '暂无描述' }}</span>
              </div>
            </li>
          </ul>
          <p v-if="!workspaces.length" class="empty">暂无工作区</p>
        </article>
      </div>
    </section>

    <aside class="side-col">
      <article class="card tasks-card">
        <h2 class="card-title">
          任务
          <span class="badge">示例</span>
        </h2>
        <ul class="list">
          <li v-for="t in tasks" :key="t.title" class="item">
            <span class="chip chip-green">
              <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
                <path d="M5 12.5l4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </span>
            <div class="item-text">
              <span class="item-title">{{ t.title }}</span>
              <span class="item-sub">{{ t.meta }}</span>
            </div>
            <span class="due">{{ t.due }}</span>
          </li>
        </ul>
      </article>
    </aside>
  </div>
</template>

<style scoped>
.dashboard {
  flex: 1;
  display: grid;
  grid-template-columns: minmax(0, 3.1fr) minmax(260px, 1fr);
  gap: 20px;
  padding: 4px 32px 32px;
  align-items: stretch;
}

.main-col {
  display: flex;
  flex-direction: column;
  gap: 20px;
  min-width: 0;
}

.row-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px;
}

.row-2 {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: 20px;
  flex: 1;
}

.side-col {
  min-width: 0;
}

/* ---------- 卡片 ---------- */
.card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 18px 18px 10px;
  border-radius: 10px;
  background: var(--card-bg);
  box-shadow: 0 1px 2px rgba(16, 32, 64, 0.06);
}

.card-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 6px;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-strong);
}

.badge {
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f4fa;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 400;
}

.list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px solid #f2f5fa;
  cursor: pointer;
  border-radius: 6px;
  transition: background-color 0.15s;
}

.item:last-child {
  border-bottom: 0;
}

.item:hover {
  background: #f7f9fd;
}

.item-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}

.item-title {
  font-size: 13px;
  color: #2f3b52;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-sub {
  font-size: 12px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chip {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  font-size: 13px;
  font-weight: 500;
}

.chip-blue {
  background: #e6f0fd;
  color: #2f6fe4;
}

.chip-soft {
  background: #f1f4fa;
  color: #7c8aa3;
}

.chip-green {
  background: #e7f7ee;
  color: #1f9d61;
}

.star {
  flex: none;
}

.due {
  flex: none;
  font-size: 12px;
  color: var(--text-muted);
}

.empty {
  margin: 8px 0 6px;
  font-size: 12px;
  color: var(--text-muted);
}

/* ---------- 图表 ---------- */
.chart-body {
  display: flex;
  gap: 18px;
  align-items: stretch;
  padding-top: 4px;
}

.chart-block {
  min-width: 0;
  flex: 1.5;
}

.donut-block {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
}

.chart-label {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--text-muted);
}

.line-chart {
  width: 100%;
  height: 84px;
  display: block;
  overflow: visible;
}

.axis {
  display: flex;
  justify-content: space-between;
  margin-top: 6px;
  font-size: 11px;
  color: var(--text-muted);
}

.donut-wrap {
  display: flex;
  justify-content: center;
}

.donut-num {
  font-size: 22px;
  font-weight: 600;
  fill: var(--text-strong);
}

.donut-sub {
  font-size: 11px;
  fill: var(--text-muted);
}

.legend {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 4px 12px;
  font-size: 12px;
  color: #4a5568;
}

.legend li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.legend-muted {
  color: var(--text-muted);
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot-blue {
  background: #2f6fe4;
}

.dot-soft {
  background: #dbe5f8;
}

@media (max-width: 1240px) {
  .dashboard {
    grid-template-columns: 1fr;
  }

  .row-3 {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 860px) {
  .dashboard {
    padding: 4px 16px 24px;
  }

  .row-3,
  .row-2 {
    grid-template-columns: 1fr;
  }

  .chart-body {
    flex-direction: column;
  }
}
</style>
