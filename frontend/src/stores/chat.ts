import { defineStore } from 'pinia'
import { ref } from 'vue'
import {
  streamChat,
  listChatSessions,
  createChatSession,
  listChatMessages,
  type ChatSession,
} from '@/api/chat'

export interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  /** 是否正在流式生成 */
  streaming?: boolean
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

  /** 加载会话列表 */
  async function loadSessions() {
    sessions.value = await listChatSessions()
  }

  /** 新建会话（可选绑定知识库），并切换到该会话 */
  async function newSession(kbId: number | null = selectedKbId.value) {
    const session = await createChatSession({ kb_id: kbId })
    await loadSessions()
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
      .map((m) => ({
        id: nextLocalId++,
        role: m.role as 'user' | 'assistant',
        content: m.content,
      }))
    const session = sessions.value.find((s) => s.id === sessionId)
    if (session) selectedKbId.value = session.kb_id
  }

  /** 发送用户消息并流式接收回复 */
  async function send(message: string) {
    if (!message.trim() || isGenerating.value) return

    // 没有选中会话时，先自动建一个，保证消息能落库
    if (currentSessionId.value == null) {
      await newSession(selectedKbId.value)
    }

    messages.value.push({
      id: nextLocalId++,
      role: 'user',
      content: message,
    })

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

    await streamChat(
      message,
      controller.signal,
      {
        onDelta(text) {
          assistantMsg.content += text
        },
        onDone() {
          assistantMsg.streaming = false
          isGenerating.value = false
          controller = null
        },
        onError(err) {
          assistantMsg.streaming = false
          assistantMsg.content += `\n[出错了: ${err.message}]`
          isGenerating.value = false
          controller = null
        },
      },
      { sessionId: currentSessionId.value, kbId: selectedKbId.value },
    )

    // 回复落库后刷新会话列表，标题等信息才会更新
    await loadSessions()
  }

  /** 停止生成 */
  function stop() {
    controller?.abort()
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
    loadSessions,
    newSession,
    selectSession,
    send,
    stop,
    clear,
  }
})
