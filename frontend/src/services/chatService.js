/**
 * src/services/chatService.js
 * ─────────────────────────────────────────────────────────────
 * Module 5 / 6 – Chat + RAG API service layer
 *
 * Connects the React frontend to:
 *   • Module 5: POST /api/chat       (direct Groq LLM - Llama 3.3 70B)
 *   • Module 6: POST /api/rag/chat   (RAG-augmented)
 *              POST /api/rag/search  (debug chunk retrieval)
 *              GET  /api/rag/health  (combined health)
 * ─────────────────────────────────────────────────────────────
 */

const API_BASE_URL = import.meta.env.VITE_API_URL || import.meta.env.VITE_API_BASE_URL?.replace(/\/api\/?$/, '') || 'http://127.0.0.1:8000'

/**
 * Helper to fetch with clear error messages on network/connection failure.
 */
async function safeFetch(url, options = {}, timeoutMs = 120_000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)

  let res
  try {
    res = await fetch(url, { ...options, signal: controller.signal })
  } catch (err) {
    clearTimeout(timer)
    if (err.name === 'AbortError') {
      throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s. The AI pipeline is still processing — please try again.`)
    }
    // If the server is momentarily reloading/starting, retry once after 600ms
    if (err.name === 'TypeError' || err.message?.includes('Failed to fetch')) {
      try {
        await new Promise((resolve) => setTimeout(resolve, 600))
        res = await fetch(url, { ...options, signal: controller.signal })
      } catch (_) {
        throw new Error(`Cannot connect to AI backend at ${API_BASE_URL}. Please ensure the Python FastAPI server is running on port 8000.`)
      }
    } else {
      throw err
    }
  }

  clearTimeout(timer)

  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const data = await res.json()
      detail = data.detail || data.message || detail
      if (typeof detail === 'object') detail = JSON.stringify(detail)
    } catch (_) {}
    throw new Error(detail)
  }

  return res.json()
}

// ── Module 5: Direct Groq chat ──────────────────────────────

/**
 * Send a message to Groq (Llama 3.3 70B Versatile with optional RAG).
 * When use_rag=true, the backend runs the full Module 6 pipeline.
 *
 * @param {string} message
 * @param {Array}  conversationHistory  [{role, content}]
 * @param {Object} options  { system_prompt, use_rag, document_ids, attachments }
 * @returns {Promise<ChatResponse>}
 */
export async function sendChatMessage(message, conversationHistory = [], options = {}) {
  const payload = {
    message: message.trim(),
    conversation_history: conversationHistory.map((m) => ({
      role:    m.role === 'assistant' ? 'assistant' : m.role,
      content: m.content,
    })),
    system_prompt:  options.system_prompt  || null,
    use_rag:        options.use_rag        ?? false,
    document_ids:   options.document_ids   || null,
    attachments:    options.attachments    || null,
  }

  return safeFetch(`${API_BASE_URL}/api/chat`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(payload),
  })
}

// ── Module 7: LangGraph Multi-Agent chat ──────────────────────

/**
 * Multi-agent orchestrated chat via LangGraph pipeline.
 * Routes through: Coordinator → Retrieval → Summarizer/Comparison → Citation → Answer
 *
 * @param {string} message
 * @param {Object} options  { user_id, company_id, conversation_id, scope, conversation_history }
 * @returns {Promise<AgentChatResponse>}
 */
export async function sendAgentMessage(message, options = {}) {
  const payload = {
    message:              message.trim(),
    user_id:              options.user_id              || 'anonymous',
    company_id:           options.company_id           || 'default',
    conversation_id:      options.conversation_id      || null,
    scope:                options.scope                || 'company',
    document_ids:         options.document_ids         || null,
    conversation_history: options.conversation_history || null,
  }

  return safeFetch(`${API_BASE_URL}/api/agent/chat`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(payload),
  }, 120_000)  // 120s: multi-agent pipeline makes multiple sequential LLM calls
}

/**
 * Stream a multi-agent chat response via SSE (POST /api/agent/chat/stream).
 *
 * Unlike sendAgentMessage this never returns a promise value — instead it fires
 * callbacks as events arrive so the UI can update incrementally.
 *
 * @param {string} message
 * @param {Object} options  { user_id, company_id, conversation_id, scope, document_ids,
 *                            conversation_history, signal,
 *                            onStatus, onToken, onCitations, onDone, onError }
 *
 *   onStatus(step, message)       — pipeline node started
 *   onToken(text)                 — next word / chunk of the answer
 *   onCitations(citations)        — array of citation objects
 *   onDone(meta)                  — final metadata object
 *   onError(errorMessage)         — fatal error
 */
export async function streamAgentMessage(message, options = {}) {
  const {
    user_id,
    company_id,
    conversation_id,
    scope,
    document_ids,
    conversation_history,
    signal,                 // AbortController.signal for Stop Generating
    onStatus    = () => {},
    onToken     = () => {},
    onCitations = () => {},
    onDone      = () => {},
    onError     = () => {},
  } = options

  const payload = {
    message:              message.trim(),
    user_id:              user_id              || 'anonymous',
    company_id:           company_id           || 'default',
    conversation_id:      conversation_id      || null,
    scope:                scope                || 'company',
    document_ids:         document_ids         || null,
    conversation_history: conversation_history || null,
  }

  let res
  try {
    res = await fetch(`${API_BASE_URL}/api/agent/chat/stream`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(payload),
      signal,
    })
  } catch (err) {
    if (err.name === 'AbortError') return           // user stopped intentionally
    onError(`Cannot connect to backend: ${err.message}`)
    return
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try { const d = await res.json(); detail = d.detail || d.message || detail } catch (_) {}
    onError(detail)
    return
  }

  const reader  = res.body.getReader()
  const decoder = new TextDecoder()
  let   buf     = ''

  const parseSSE = (raw) => {
    // SSE frames are separated by blank lines; each frame has `event:` and `data:` lines
    const frames = raw.split(/\n\n+/)
    for (const frame of frames) {
      if (!frame.trim()) continue
      let eventName = 'message'
      let dataLine  = ''
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) eventName = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLine = line.slice(5).trim()
        // SSE keep-alive comments (": ping") are silently ignored
      }
      if (!dataLine) continue
      try {
        const data = JSON.parse(dataLine)
        if      (eventName === 'status')    onStatus(data.step, data.message)
        else if (eventName === 'token')     onToken(data.text)
        else if (eventName === 'citations') onCitations(data.citations)
        else if (eventName === 'done')      onDone(data)
        else if (eventName === 'error')     onError(data.message)
      } catch (_) { /* malformed JSON — skip */ }
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      // Process complete frames (terminated by \n\n)
      const boundary = buf.lastIndexOf('\n\n')
      if (boundary !== -1) {
        parseSSE(buf.slice(0, boundary + 2))
        buf = buf.slice(boundary + 2)
      }
    }
    if (buf.trim()) parseSSE(buf)
  } catch (err) {
    if (err.name !== 'AbortError') onError(err.message)
  } finally {
    reader.releaseLock()
  }
}

// ── Module 6: RAG-specific chat (dedicated endpoint) ──────────

/**
 * RAG-augmented chat via dedicated /api/rag/chat endpoint.
 * Returns richer metadata: citations, retrieval_time, generation_time, etc.
 *
 * @param {string} message
 * @param {Object} options  { top_k, similarity_threshold, document_ids, system_prompt, conversation_history }
 * @returns {Promise<RAGChatResponse>}
 */
export async function sendRAGMessage(message, options = {}) {
  const payload = {
    message: message.trim(),
    top_k:                options.top_k                ?? 5,
    similarity_threshold: options.similarity_threshold ?? 0.3,
    document_ids:         options.document_ids         || null,
    system_prompt:        options.system_prompt        || null,
    conversation_history: options.conversation_history || null,
    attachments:          options.attachments          || null,
  }

  return safeFetch(`${API_BASE_URL}/api/rag/chat`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(payload),
  })
}

/**
 * Debug: retrieve document chunks without calling LLM.
 *
 * @param {string} query
 * @param {Object} options  { top_k, similarity_threshold, document_ids }
 * @returns {Promise<SearchResponse>}
 */
export async function searchDocuments(query, options = {}) {
  const payload = {
    query: query.trim(),
    top_k:                options.top_k                ?? 10,
    similarity_threshold: options.similarity_threshold ?? 0.0,
    document_ids:         options.document_ids         || null,
  }

  return safeFetch(`${API_BASE_URL}/api/rag/search`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify(payload),
  })
}

// ── Health checks ─────────────────────────────────────────────

/** Verify Groq LLM connectivity (Module 5). */
export async function checkLLMHealth() {
  return safeFetch(`${API_BASE_URL}/api/chat/health`)
}

/** Verify FAISS + embedder + LLM combined health (Module 6). */
export async function checkRAGHealth() {
  return safeFetch(`${API_BASE_URL}/api/rag/health`)
}

/** Retrieve current LLM + RAG configuration. */
export async function getLLMConfig() {
  return safeFetch(`${API_BASE_URL}/api/chat/config`)
}

/** Parse a file transiently for direct attachment in chat. */
export async function parseChatFile(file) {
  const formData = new FormData()
  formData.append('file', file)

  return safeFetch(`${API_BASE_URL}/api/chat/parse-file`, {
    method: 'POST',
    body:   formData,
  })
}

// ── Conversation management (Module 9 – Chat History) ─────────

/**
 * Fetch all conversations for the authenticated user.
 * GET /api/conversations?user_id=:uid
 *
 * @param {string} userId
 * @returns {Promise<{ conversations: Array, total: number }>}
 */
export async function fetchConversations(userId) {
  return safeFetch(`${API_BASE_URL}/api/conversations?user_id=${encodeURIComponent(userId)}`)
}

/**
 * Fetch all messages for a specific conversation.
 * GET /api/conversations/:id/messages?user_id=:uid
 *
 * @param {string} convId
 * @param {string} userId
 * @returns {Promise<{ messages: Array, total: number, conversation_id: string }>}
 */
export async function fetchMessages(convId, userId) {
  return safeFetch(
    `${API_BASE_URL}/api/conversations/${encodeURIComponent(convId)}/messages?user_id=${encodeURIComponent(userId)}`
  )
}

/**
 * Create a new conversation for the authenticated user.
 * POST /api/conversations
 *
 * @param {string} userId
 * @param {string} title
 * @returns {Promise<{ success: boolean, conversation: object }>}
 */
export async function createConversation(userId, title = 'New Conversation') {
  return safeFetch(`${API_BASE_URL}/api/conversations`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({ user_id: userId, title }),
  })
}

/**
 * Append a message (user or assistant) to a conversation.
 * POST /api/conversations/:id/messages
 *
 * @param {string} convId
 * @param {string} userId
 * @param {string} role 'user' | 'assistant'
 * @param {string} content
 * @param {Array|null} sources
 * @returns {Promise<{ success: boolean, message: object }>}
 */
export async function appendMessage(convId, userId, role, content, sources = null) {
  return safeFetch(`${API_BASE_URL}/api/conversations/${encodeURIComponent(convId)}/messages`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({
      user_id: userId,
      role,
      content,
      sources: sources && sources.length > 0 ? sources : null,
    }),
  })
}

/**
 * Generate a dynamic 3-5 word title for a conversation using LLM.
 * POST /api/conversations/:id/generate-title
 *
 * @param {string} convId
 * @param {string} userId
 * @param {string} userMessage
 * @returns {Promise<{ success: boolean, title: string }>}
 */
export async function generateConversationTitle(convId, userId, userMessage) {
  return safeFetch(`${API_BASE_URL}/api/conversations/${encodeURIComponent(convId)}/generate-title`, {
    method:  'POST',
    headers: { 'Content-Type': 'application/json' },
    body:    JSON.stringify({
      user_id:      userId,
      user_message: userMessage,
    }),
  })
}

/**
 * Delete a conversation and all its messages.
 * DELETE /api/conversations/:id?user_id=:uid
 *
 * @param {string} convId
 * @param {string} userId
 * @returns {Promise<void>}  — 204 No Content; safeFetch handles non-JSON 204 gracefully.
 */
export async function deleteConversation(convId, userId) {
  // 204 returns no body — wrap safeFetch to handle the empty response
  let res
  try {
    res = await fetch(
      `${API_BASE_URL}/api/conversations/${encodeURIComponent(convId)}?user_id=${encodeURIComponent(userId)}`,
      { method: 'DELETE' }
    )
  } catch (err) {
    if (err.name === 'TypeError' || err.message?.includes('Failed to fetch')) {
      try {
        await new Promise((resolve) => setTimeout(resolve, 600))
        res = await fetch(
          `${API_BASE_URL}/api/conversations/${encodeURIComponent(convId)}?user_id=${encodeURIComponent(userId)}`,
          { method: 'DELETE' }
        )
      } catch (_) {
        throw new Error(`Cannot connect to AI backend at ${API_BASE_URL}. Please ensure the Python FastAPI server is running on port 8000.`)
      }
    } else {
      throw err
    }
  }
  if (!res.ok && res.status !== 204) {
    let detail = `HTTP ${res.status}`
    try {
      const data = await res.json()
      detail = data.detail || data.message || detail
    } catch (_) {}
    throw new Error(detail)
  }
  // 204 — success, no body
}

