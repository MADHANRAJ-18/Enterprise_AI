/**
 * src/services/comparisonService.js
 * ─────────────────────────────────────────────────────────────
 * Document Comparison API client.
 * Connects the React UI to POST /api/documents/compare.
 * ─────────────────────────────────────────────────────────────
 */

const API_BASE_URL =
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL?.replace(/\/api\/?$/, '') ||
  'http://127.0.0.1:8000'

async function safeFetch(url, options = {}, timeoutMs = 120_000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)

  let res
  try {
    res = await fetch(url, { ...options, signal: controller.signal })
  } catch (err) {
    clearTimeout(timer)
    if (err.name === 'AbortError') {
      throw new Error(`Comparison request timed out after ${Math.round(timeoutMs / 1000)}s. Please try again.`)
    }
    if (err.name === 'TypeError' || err.message?.includes('Failed to fetch')) {
      throw new Error(`Cannot connect to AI backend at ${API_BASE_URL}. Ensure the backend server is running.`)
    }
    throw err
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

/**
 * Compares two authorized documents.
 * @param {string} documentAId - UUID of Document A
 * @param {string} documentBId - UUID of Document B
 * @param {string} userId - Authenticated user UUID
 * @returns {Promise<DocumentComparisonResponse>}
 */
export async function compareDocuments(documentAId, documentBId, userId) {
  if (!documentAId || !documentBId) {
    throw new Error('Please select both Document A and Document B to compare.')
  }
  if (documentAId === documentBId) {
    throw new Error('Cannot compare a document with itself. Please select two distinct documents.')
  }
  if (!userId) {
    throw new Error('User authentication is required to perform document comparison.')
  }

  const endpoint = `${API_BASE_URL}/api/documents/compare`
  return safeFetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      document_a_id: documentAId,
      document_b_id: documentBId,
      user_id: userId,
    }),
  })
}
