import { defineStore } from 'pinia'
import { ref } from 'vue'
import { streamChat } from '@/api/chat'

export interface Message {
  id: number
  role: 'user' | 'assistant'
  content: string
  /** 是否正在流式生成 */
  streaming?: boolean
}

let nextId = 1

export const useChatStore = defineStore('chat', () => {
  const messages = ref<Message[]>([])
  const isGenerating = ref(false)
  let controller: AbortController | null = null

  /** 发送用户消息并流式接收回复 */
  async function send(message: string) {
    if (!message.trim() || isGenerating.value) return

    // 追加用户消息
    messages.value.push({
      id: nextId++,
      role: 'user',
      content: message,
    })

    // 追加一条空的助手消息，后续增量填充
    messages.value.push({
      id: nextId++,
      role: 'assistant',
      content: '',
      streaming: true,
    })
    // 从响应式数组里取出最后一个元素的引用，保证后续修改能触发视图更新
    const assistantMsg = messages.value[messages.value.length - 1]!

    isGenerating.value = true
    controller = new AbortController()

    await streamChat(message, controller.signal, {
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
    })
  }

  /** 停止生成 */
  function stop() {
    controller?.abort()
  }

  /** 清空对话 */
  function clear() {
    messages.value = []
  }

  return { messages, isGenerating, send, stop, clear }
})
