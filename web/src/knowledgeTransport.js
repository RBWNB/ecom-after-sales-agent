export const knowledgeStates = {
  PARSE_PENDING: '等待解析', PARSING: '正在解析', AWAITING_CONFIRMATION: '待核对确认',
  INDEX_PENDING: '已确认，待索引', INDEXING: '正在建索引', READY: '索引已发布（检索与回答需单独开启）', FAILED: '处理失败', RETIRED: '已失效',
}

export function knowledgeMetadata(form, requestId) {
  const list = value => value.split(/[,，\n]/).map(x => x.trim()).filter(Boolean)
  return { request_id: requestId, title: form.title.trim(), category: form.category.trim(),
    product_refs: list(form.products), material_refs: list(form.materials), aliases: list(form.aliases), synthetic: form.synthetic }
}

export function validateKnowledgeFile(file) {
  if (!file || !/\.(txt|md|docx|pdf)$/i.test(file.name)) return '请选择 TXT、Markdown、DOCX 或文字型 PDF 文件。'
  if (!file.size || file.size > 10 * 1024 * 1024) return '文件不能为空，体积不得超过 10 MiB。'
  return ''
}

export function createKnowledgeTransport(fetchImpl, base = '/api/admin/knowledge') {
  async function request(path, options = {}) {
    const response = await fetchImpl(base + path, { cache: 'no-store', ...options })
    if (!response.ok) {
      const error = new Error(({ 400: '资料未通过校验，请核对文件和字段。', 403: '当前账号无权维护知识资料。',
        404: '知识库能力未开启，或该记录不存在。', 409: '资料状态已变化，请刷新后重试原操作。',
        413: '文件过大，请选择不超过 10 MiB 的文件。' })[response.status] || '操作结果尚未确认，请保留原资料并刷新或重试。')
      error.status = response.status
      throw error
    }
    return response.status === 204 ? null : response.json()
  }
  const json = body => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  return {
    list: (offset = 0, signal) => request(`/documents?offset=${offset}`, { signal }),
    detail: (id, signal) => request(`/versions/${encodeURIComponent(id)}`, { signal }),
    upload: (metadata, file, documentId, signal) => {
      const data = new FormData()
      data.append('metadata', new Blob([JSON.stringify(metadata)], { type: 'application/json' }))
      data.append('file', file)
      return request(documentId ? `/documents/${encodeURIComponent(documentId)}/versions` : '/documents', { method: 'POST', body: data, signal })
    },
    confirm: (item, signal, metadata) => request(`/versions/${encodeURIComponent(item.version_id)}/confirm`, { method: 'POST', ...json({ confirmed: true, snapshot_hash: item.snapshot_hash, metadata }), signal }),
    control: (item, action, signal) => request(`/versions/${encodeURIComponent(item.version_id)}/control`, {
      method:'POST', ...json({action, revision:item.control_revision}), signal,
    }),
    retry: (id, signal) => request(`/versions/${encodeURIComponent(id)}/retry`, { method: 'POST', signal }),
    remove: (id, signal) => request(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE', signal }),
  }
}

export function knowledgeFailure(item) {
  const messages = {
    INDEX_USAGE_UNKNOWN: '向量服务调用结果未知，索引已暂停。请管理员核对用量后再重试，无需重复上传。',
    INDEX_BUDGET_EXHAUSTED: '向量服务额度不足，请管理员核对预算后重试原版本。',
    INDEX_REJECTED: '索引校验未通过，请核对长句、表格行及索引配置。',
  }
  if (!item.confirmed_at && item.metadata?.mineru) {
    return '云端解析未完成，请核对 MinerU 配置、文件文字层和表格结构。重试会查询原批次，不会重新提交原件。'
  }
  return messages[item.safe_error_code] || (item.confirmed_at
    ? '索引结果尚未确认，当前版本未发布。请先检查向量服务和调用账本，已有发布版继续保留。'
    : '解析未完成，请核对文件文字层和解析服务配置。')
}

// A new selection seeds the editable fields once. Polls never overwrite staff edits.
export function reviewFields(item) {
  const meta = item.metadata
  const hints = meta.suggestions || []
  const values = key => [...new Set(hints.filter(h => h.field === key && h.matched).map(h => h.value))]
  const products = values('product_refs')
  const demo = hints.some(h => h.field === 'synthetic') ||
    item.snapshot.blocks.some(b => /虚构演示|演示资料|模拟资料/.test(b.text))
  return {
    title: values('title')[0] || meta.title, category: values('category')[0] || '',
    products: products.join('，'), materials: values('material_refs').join('，'),
    aliases: products.length > 1 ? '' : values('aliases').join('，'),
    synthetic: demo ? true : null, demo,
  }
}

export function previewMarkdown(snapshot) {
  return snapshot.blocks.map(b => {
    if (b.kind !== 'table_row') return b.text
    const [head, ...body] = b.text.split('\n')
    return [head, head.split('|').map(() => '---').join(' | '), ...body].join('\n')
  }).join('\n\n')
}
