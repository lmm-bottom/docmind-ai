import { defineStore } from 'pinia'
import { ref } from 'vue'
import { ApiError } from '@/api/request'
import {
  streamChat,
  listChatSessions,
  createChatSession,
  listChatMessages,
  updateChatSession,
  deleteChatSession,
  type ChatSession,
  type Citation,
} from '@/api/chat'

export interface DocItem {
  id: number
  /** 所属知识库：全库列表时每条都要标出来 */
  kb_id?: number
  kb_name?: string
  filename: string
  status: string
  chunk_count: number
  error_msg: string | null
  created_at: string | null
}

export interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  /** 是否正在流式生成 */
  streaming?: boolean
  /** 文档列表结果（kbId 为 null 表示全部知识库） */
  docList?: {
    kbId: number | null
    kbName: string
    documents: DocItem[]
    summary: string
  }
  /** RAG 引用来源，index 与正文里的 [n] 标号对应 */
  citations?: Citation[]
}

let nextLocalId = 1

export const useChatStore = defineStore('chat', () => {
  const messages = ref<Message[]>([])
  const isGenerating = ref(false)
  let controller: AbortController | null = null

  // 会话与知识库上下文
  const sessions = ref<ChatSession[]>([])
  const currentSessionId = ref<number | null>(null)
  const selectedKbId = ref<number | null>(null)
  // 工作台里勾选的「来源文档」：空数组表示全部来源（与未选知识库同义）
  const selectedDocIds = ref<number[]>([])

  /** 加载会话列表 */
  async function loadSessions() {
    sessions.value = await listChatSessions()
  }

  /** 新建会话（可选绑定知识库），并切换到该会话 */
  async function newSession(kbId: number | null = selectedKbId.value) {
    const session = await createChatSession({ kb_id: kbId })
    // 创建接口已返回完整对象，直接插到列表最前即可，不必重新拉全量
    sessions.value.unshift(session)
    currentSessionId.value = session.id
    selectedKbId.value = session.kb_id
    messages.value = []
    return session
  }

  /** 切换会话：载入该会话的历史消息 */
  async function selectSession(sessionId: number | null) {
    currentSessionId.value = sessionId
    if (sessionId == null) {
      messages.value = []
      return
    }
    const records = await listChatMessages(sessionId)
    messages.value = records
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .map((m) => {
        const msg: Message = {
          id: nextLocalId++,
          role: m.role as 'user' | 'assistant',
          content: m.content,
        }
        // 还原落库的结构化快照，切会话/刷新后列表不丢
        const docList = m.attachments?.doc_list as
          | {
              kb_id: number | null
              kb_name: string
              documents: DocItem[]
              summary: string
            }
          | undefined
        if (docList) {
          msg.docList = {
            kbId: docList.kb_id ?? null,
            kbName: docList.kb_name,
            documents: docList.documents ?? [],
            summary: docList.summary ?? '',
          }
        }
        // 引用来源同样落库，切会话/刷新后仍能看到当时依据了哪些片段
        if (m.citations?.length) {
          msg.citations = m.citations
        }
        return msg
      })
    const session = sessions.value.find((s) => s.id === sessionId)
    if (session) selectedKbId.value = session.kb_id
  }

  /** 发送用户消息并流式接收回复；返回是否成功（失败时请求层已弹窗） */
  async function send(
    message: string,
    options: { appendUser?: boolean } = {},
  ): Promise<boolean> {
    if (!message.trim() || isGenerating.value) return false
    const { appendUser = true } = options

    // 首次发消息时才真正创建会话（消息需要 session_id 才能落库）。
    // 进页面、切换知识库都不会走到这里，避免产生空会话。
    if (currentSessionId.value == null) {
      await newSession(selectedKbId.value)
    }

    if (appendUser) {
      messages.value.push({
        id: nextLocalId++,
        role: 'user',
        content: message,
      })
    }

    // 追加一条空的助手消息，后续增量填充
    messages.value.push({
      id: nextLocalId++,
      role: 'assistant',
      content: '',
      streaming: true,
    })
    // 从响应式数组里取出最后一个元素的引用，保证后续修改能触发视图更新
    const assistantMsg = messages.value[messages.value.length - 1]!

    isGenerating.value = true
    controller = new AbortController()

    let ok = true
    try {
      await streamChat(
        message,
        controller.signal,
        {
          onDelta(text) {
            assistantMsg.content += text
          },
          onEvent(name, payload) {
            const data = payload as Record<string, unknown>
            if (name === 'doc_list') {
              assistantMsg.content = String(data.summary ?? '')
              assistantMsg.docList = {
                kbId: data.kb_id == null ? null : Number(data.kb_id),
                kbName: String(data.kb_name ?? ''),
                documents: (data.documents as DocItem[]) ?? [],
                summary: String(data.summary ?? ''),
              }
            } else if (name === 'citations') {
              // 引用先于正文到达，直接挂到消息上即可
              assistantMsg.citations = (data.citations as Citation[]) ?? []
            }
          },
          onDone() {
            assistantMsg.streaming = false
            isGenerating.value = false
            controller = null
          },
          onError(err) {
            assistantMsg.streaming = false
            // 请求层已统一弹窗的错误，不再重复写进气泡
            if (!(err instanceof ApiError)) {
              assistantMsg.content += `\n[出错了: ${err.message}]`
            }
            isGenerating.value = false
            controller = null
          },
        },
      { sessionId: currentSessionId.value, kbId: selectedKbId.value, docIds: selectedDocIds.value },
      )
    } catch (err) {
      // 请求在拿到响应前就失败了（如来源文档失效 404、服务 500）：
      // 这里必须自己收尾，否则 isGenerating 会一直卡在 true，输入框永久禁用
      ok = false
      assistantMsg.streaming = false
      if (!assistantMsg.content) {
        messages.value = messages.value.filter((msg) => msg !== assistantMsg)
      }
      if (!(err instanceof ApiError)) {
        console.error('发送消息失败', err)
      }
    } finally {
      isGenerating.value = false
      controller = null
    }

    if (!ok) return false

    // 标题由后端用首条用户消息生成（见 _append_message，截断 50 字）。
    // 这里本地同步一份，不必为它再请求一次列表接口。
    const current = sessions.value.find((s) => s.id === currentSessionId.value)
    if (current && !current.title) {
      current.title = message.slice(0, 50)
    }
    return true
  }

  /** 停止生成 */
  function stop() {
    controller?.abort()
  }

  /** 改会话标题 */
  async function renameSession(sessionId: number, title: string) {
    const updated = await updateChatSession(sessionId, { title })
    const target = sessions.value.find((s) => s.id === sessionId)
    // 接口已返回完整对象，本地同步一份即可，不必重拉列表
    if (target) target.title = updated.title
  }

  /** 删除会话（后端级联删除其消息） */
  async function removeSession(sessionId: number) {
    await deleteChatSession(sessionId)
    sessions.value = sessions.value.filter((s) => s.id !== sessionId)
    // 删掉的是当前会话时，回到"未选中"状态，避免后续消息写进已删除的会话
    if (currentSessionId.value === sessionId) {
      currentSessionId.value = null
      messages.value = []
    }
  }

  /** 清空当前对话显示（不删除后端会话） */
  function clear() {
    messages.value = []
  }

  return {
    messages,
    isGenerating,
    sessions,
    currentSessionId,
    selectedKbId,
    selectedDocIds,
    loadSessions,
    newSession,
    selectSession,
    send,
    stop,
    renameSession,
    removeSession,
    clear,
  }
})
