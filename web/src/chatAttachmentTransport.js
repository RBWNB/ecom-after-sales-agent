import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { portalFetch, portalRequest } from './portalTransport.js'

export function useChatAttachments(path) {
  const items = ref([])
  const available = ref(false)
  let disabled = false
  let generation = 0
  let timer
  async function refresh() {
    const endpoint = path.value
    if (!endpoint || disabled) return
    const request = ++generation
    try {
      const rows = await portalRequest(endpoint)
      if (request !== generation) return
      items.value = rows
      available.value = true
    } catch (failure) {
      if (request !== generation) return
      if (failure.status === 404 || failure.status === 403) {
        disabled = true
        available.value = false
        items.value = []
      }
    }
  }

  watch(path, () => {
    ++generation
    disabled = false
    available.value = false
    items.value = []
    refresh()
  }, { immediate: true })

  onMounted(() => { timer = setInterval(() => { if (!document.hidden) refresh() }, 3500) })
  onBeforeUnmount(() => { ++generation; clearInterval(timer) })
  return { items, available, refresh }
}

export async function uploadChatAttachment(path, file, request) {
  const response = await portalFetch(path + '?request_id=' + encodeURIComponent(request), {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  })
  if (response.ok) return response.json()
  throw new Error({
    401:'登录已过期，请重新登录。',
    403:'当前账号无权在此会话上传图片。',
    404:'会话已无法读取，请返回订单重新打开。',
    409:'图片请求仍在处理或已变化，请稍后重试。',
    413:'图片超过 5 MB 或分辨率过高。',
    415:'请选择可读取的 JPEG、PNG 或 WebP 图片。',
  }[response.status] || '图片发送失败，请重试。')
}

export function attachmentTime(value) {
  if (!value) return 0
  const text = value.replace(' ', 'T')
  return Date.parse(/(?:Z|[+-]\d\d:\d\d)$/i.test(text) ? text : text + 'Z') || 0
}
