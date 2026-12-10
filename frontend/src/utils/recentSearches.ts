/**
 * 最近搜索记录：只存关键词，存在 localStorage，用于首页「最近搜索」卡片。
 * 搜索历史属于纯前端偏好，不上后端。
 */
const STORAGE_KEY = 'docmind:recent-searches'
const LIMIT = 6

export function getRecentSearches(): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const parsed: unknown = raw ? JSON.parse(raw) : []
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item): item is string => typeof item === 'string').slice(0, LIMIT)
  } catch {
    // 隐私模式或数据被手改坏：直接当没有历史
    return []
  }
}

export function pushRecentSearch(keyword: string): void {
  const q = keyword.trim()
  if (!q) return
  const list = getRecentSearches().filter((item) => item !== q)
  list.unshift(q)
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list.slice(0, LIMIT)))
  } catch {
    // 写不进去不影响搜索本身
  }
}
