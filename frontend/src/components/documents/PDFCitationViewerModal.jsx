/**
 * PDFCitationViewerModal.jsx
 * ─────────────────────────────────────────────────────────────
 * Option A: Clean Citation Snippet Card alongside PDF Viewer
 * 
 * Provides an evidence-grounded side-by-side reading experience:
 * - Left Panel: Verified Citation Snippet Card displaying exact excerpt,
 *   source document metadata, page reference, and multi-citation navigation.
 * - Right Panel: Clean, high-fidelity PDF canvas with page flip, zoom,
 *   and smooth navigation directly to cited pages.
 * ─────────────────────────────────────────────────────────────
 */

import React, { useState, useEffect, useRef, useMemo } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import {
  X,
  FileText,
  ChevronLeft,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  Download,
  AlertCircle,
  Loader2,
  Quote,
  Copy,
  Check,
  PanelLeftClose,
  PanelLeftOpen,
  ArrowRight,
  Sparkles,
  Layers,
  BookOpen,
} from 'lucide-react'
import * as pdfjsLib from 'pdfjs-dist'
import pdfjsWorker from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import 'pdfjs-dist/web/pdf_viewer.css'
import { getDocumentFileUrl } from '../../services/documentService'

// Configure PDF.js worker
try {
  pdfjsLib.GlobalWorkerOptions.workerSrc = pdfjsWorker
} catch (e) {
  console.warn('[PDFViewer] Worker setup fallback notice:', e)
}

/**
 * @param {object|null} citation   - Active citation object { document_id, file_name, page_number, source_text, text_preview, all_citations }
 * @param {string}      userId     - Authenticated user ID for permission verification
 * @param {Function}    onClose    - Close callback
 */
export function PDFCitationViewerModal({ citation, userId, onClose }) {
  const isOpen = !!citation

  // 1. Build list of all related citations for multi-citation navigation
  const citationsList = useMemo(() => {
    if (!citation) return []
    const rawList = citation.all_citations || citation.citations || []
    if (Array.isArray(rawList) && rawList.length > 0) {
      return rawList
    }
    return [citation]
  }, [citation])

  // Track active citation index within the list
  const [activeIndex, setActiveIndex] = useState(0)

  // Reset activeIndex when citation opens or changes externally
  useEffect(() => {
    if (!citation) {
      setActiveIndex(0)
      return
    }
    const idx = citationsList.findIndex(
      (c) =>
        c.document_id === citation.document_id &&
        (c.page_number || c.page || 1) === (citation.page_number || citation.page || 1) &&
        (c.source_text || c.text_preview || '') === (citation.source_text || citation.text_preview || '')
    )
    setActiveIndex(idx >= 0 ? idx : 0)
  }, [citation, citationsList])

  // Current active citation item
  const currentCitation = citationsList[activeIndex] || citation

  // UI States
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [copied, setCopied] = useState(false)
  const [expandedExcerpt, setExpandedExcerpt] = useState(false)

  // Viewer State
  const [pdfDoc, setPdfDoc] = useState(null)
  const [loadedDocId, setLoadedDocId] = useState(null)
  const [totalPages, setTotalPages] = useState(0)
  const [currentPage, setCurrentPage] = useState(1)
  const [scale, setScale] = useState(1.15)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [resolvedFileUrl, setResolvedFileUrl] = useState(null)

  // DOM Refs
  const canvasRef = useRef(null)
  const textLayerRef = useRef(null)
  const renderTaskRef = useRef(null)
  const containerRef = useRef(null)

  // Target page and excerpt
  const targetDocId = currentCitation?.document_id
  const citedPageNumber = Number(currentCitation?.page_number || currentCitation?.page || 1)
  const rawExcerpt =
    currentCitation?.source_text ||
    currentCitation?.text_preview ||
    currentCitation?.full_text ||
    ''
  const citationExcerpt = typeof rawExcerpt === 'string' ? rawExcerpt.trim() : ''
  const fileName = currentCitation?.file_name || 'Document'
  const isPdf = fileName.toLowerCase().endsWith('.pdf')

  // Copy excerpt to clipboard
  const handleCopyExcerpt = async () => {
    if (!citationExcerpt) return
    try {
      await navigator.clipboard.writeText(citationExcerpt)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (e) {
      console.warn('Failed to copy text:', e)
    }
  }

  // Navigate directly to the cited page
  const handleJumpToCitedPage = () => {
    if (citedPageNumber > 0 && citedPageNumber <= (totalPages || 1)) {
      setCurrentPage(citedPageNumber)
    }
  }

  // Multi-citation switches
  const handleNextCitation = () => {
    if (activeIndex < citationsList.length - 1) {
      setActiveIndex(activeIndex + 1)
    }
  }

  const handlePrevCitation = () => {
    if (activeIndex > 0) {
      setActiveIndex(activeIndex - 1)
    }
  }

  // 1. Fetch document URL and load PDF when document_id changes
  useEffect(() => {
    if (!targetDocId || !isOpen) {
      setPdfDoc(null)
      setLoadedDocId(null)
      setError(null)
      setResolvedFileUrl(null)
      return
    }

    // If already loaded this document, just update current page
    if (loadedDocId === targetDocId && pdfDoc) {
      setCurrentPage(citedPageNumber > 0 ? citedPageNumber : 1)
      return
    }

    let isMounted = true
    setLoading(true)
    setError(null)

    async function loadDocument() {
      try {
        const { url, error: fetchErr } = await getDocumentFileUrl(targetDocId, userId)
        if (!isMounted) return

        if (fetchErr || !url) {
          setError(fetchErr || 'Failed to obtain authorized document access.')
          setLoading(false)
          return
        }

        setResolvedFileUrl(url)

        if (!isPdf) {
          setLoading(false)
          setLoadedDocId(targetDocId)
          return
        }

        const loadingTask = pdfjsLib.getDocument({
          url,
          withCredentials: false,
          cMapUrl: `https://unpkg.com/pdfjs-dist@${pdfjsLib.version || '6.3.289'}/cmaps/`,
          cMapPacked: true,
        })

        const loaded = await loadingTask.promise
        if (!isMounted) return

        setPdfDoc(loaded)
        setLoadedDocId(targetDocId)
        setTotalPages(loaded.numPages)
        setCurrentPage(citedPageNumber > 0 ? citedPageNumber : 1)
        setLoading(false)
      } catch (err) {
        if (!isMounted) return
        console.error('[PDFViewer] Error loading document:', err)
        setError(`Failed to load document: ${err.message || err}`)
        setLoading(false)
      }
    }

    loadDocument()

    return () => {
      isMounted = false
    }
  }, [targetDocId, userId, isPdf, isOpen])

  // When activeIndex changes on the same document, update currentPage to citedPage
  useEffect(() => {
    if (pdfDoc && citedPageNumber > 0) {
      setCurrentPage(citedPageNumber)
    }
  }, [activeIndex, citedPageNumber, pdfDoc])

  // 2. Render Page Canvas
  useEffect(() => {
    if (!pdfDoc || !isOpen || !isPdf || currentPage < 1 || currentPage > totalPages) {
      return
    }

    let isCancelled = false

    async function renderPage() {
      try {
        if (renderTaskRef.current) {
          renderTaskRef.current.cancel()
        }

        const page = await pdfDoc.getPage(currentPage)
        if (isCancelled) return

        const canvas = canvasRef.current
        const textLayerDiv = textLayerRef.current
        if (!canvas) return

        const viewport = page.getViewport({ scale })

        const pixelRatio = window.devicePixelRatio || 1
        canvas.height = viewport.height * pixelRatio
        canvas.width = viewport.width * pixelRatio
        canvas.style.height = `${viewport.height}px`
        canvas.style.width = `${viewport.width}px`

        const ctx = canvas.getContext('2d')
        ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0)

        const renderContext = {
          canvasContext: ctx,
          viewport,
        }

        renderTaskRef.current = page.render(renderContext)
        await renderTaskRef.current.promise
        if (isCancelled) return

        // Render clean selectable text layer
        if (textLayerDiv) {
          textLayerDiv.innerHTML = ''
          textLayerDiv.style.height = `${viewport.height}px`
          textLayerDiv.style.width = `${viewport.width}px`
          textLayerDiv.style.setProperty('--scale-factor', scale)

          const textContent = await page.getTextContent()
          if (isCancelled) return

          if (pdfjsLib.TextLayer) {
            const textLayer = new pdfjsLib.TextLayer({
              textContentSource: textContent,
              container: textLayerDiv,
              viewport,
            })
            await textLayer.render()
          }
        }
      } catch (err) {
        if (err?.name === 'RenderingCancelledException') return
        console.warn('[PDFViewer] Render page notice:', err)
      }
    }

    renderPage()

    return () => {
      isCancelled = true
    }
  }, [pdfDoc, currentPage, scale, isPdf, totalPages, isOpen])

  // Key listeners (Esc to close, Left/Right for pages)
  useEffect(() => {
    function handleKeyDown(e) {
      if (e.key === 'Escape') onClose?.()
      if (e.key === 'ArrowLeft') setCurrentPage((p) => Math.max(1, p - 1))
      if (e.key === 'ArrowRight') setCurrentPage((p) => Math.min(totalPages || 1, p + 1))
    }
    if (isOpen) {
      window.addEventListener('keydown', handleKeyDown)
      return () => window.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen, totalPages, onClose])

  if (!isOpen) return null

  return (
    <AnimatePresence>
      <div className="fixed inset-0 z-50 bg-black/85 backdrop-blur-xs flex items-center justify-center p-2 sm:p-4 select-none">
        <motion.div
          initial={{ opacity: 0, scale: 0.97 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={{ opacity: 0, scale: 0.97 }}
          transition={{ duration: 0.18, ease: 'easeOut' }}
          className="bg-surface-900 border border-surface-700/80 rounded-2xl shadow-2xl flex flex-col w-full h-[94vh] max-w-7xl overflow-hidden"
          onClick={(e) => e.stopPropagation()}
        >
          {/* ── TOP HEADER / TOOLBAR ─────────────────────────────────── */}
          <div className="flex items-center justify-between px-4 py-2.5 bg-surface-900 border-b border-surface-800 text-surface-200 gap-3">
            {/* Left: Document info & Sidebar Toggle */}
            <div className="flex items-center gap-2.5 min-w-0">
              <button
                type="button"
                onClick={() => setSidebarOpen((v) => !v)}
                className={`p-1.5 rounded-lg border transition-colors ${
                  sidebarOpen
                    ? 'bg-primary-500/15 border-primary-500/30 text-primary-400 hover:bg-primary-500/25'
                    : 'bg-surface-800 border-surface-700 text-surface-400 hover:text-surface-200'
                }`}
                title={sidebarOpen ? 'Collapse Citation Panel' : 'Show Citation Panel'}
              >
                {sidebarOpen ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}
              </button>

              <div className="flex items-center gap-2 min-w-0">
                <div className="p-1.5 rounded-lg bg-surface-800 text-primary-400 border border-surface-700/80 flex-shrink-0">
                  <FileText size={16} />
                </div>
                <div className="min-w-0">
                  <h3 className="text-xs font-semibold text-surface-100 truncate max-w-[200px] sm:max-w-xs md:max-w-sm" title={fileName}>
                    {fileName}
                  </h3>
                  <div className="flex items-center gap-1.5 text-[10px] text-surface-400">
                    <span className="inline-flex items-center gap-1 text-primary-400 font-medium">
                      <Sparkles size={10} /> Option A Citation View
                    </span>
                    {currentCitation?.scope && (
                      <>
                        <span>•</span>
                        <span className="uppercase text-[9px] px-1 rounded bg-surface-800 text-surface-400">
                          {currentCitation.scope}
                        </span>
                      </>
                    )}
                  </div>
                </div>
              </div>

              {/* Multi-citation Switcher (if > 1 citation) */}
              {citationsList.length > 1 && (
                <div className="hidden lg:flex items-center gap-1 ml-2 px-2 py-0.5 rounded-lg bg-surface-800/90 border border-surface-700/80 text-xs">
                  <span className="text-[11px] text-surface-400 font-medium">Citation:</span>
                  <button
                    type="button"
                    onClick={handlePrevCitation}
                    disabled={activeIndex === 0}
                    className="p-1 rounded hover:bg-surface-700 disabled:opacity-30 disabled:pointer-events-none text-surface-300"
                    title="Previous Citation"
                  >
                    <ChevronLeft size={13} />
                  </button>
                  <span className="text-[11px] font-mono text-primary-400 font-semibold px-1">
                    {activeIndex + 1} / {citationsList.length}
                  </span>
                  <button
                    type="button"
                    onClick={handleNextCitation}
                    disabled={activeIndex === citationsList.length - 1}
                    className="p-1 rounded hover:bg-surface-700 disabled:opacity-30 disabled:pointer-events-none text-surface-300"
                    title="Next Citation"
                  >
                    <ChevronRight size={13} />
                  </button>
                </div>
              )}
            </div>

            {/* Center: Page Controls (PDF only) */}
            {isPdf && totalPages > 0 && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  disabled={currentPage <= 1}
                  className="p-1.5 rounded-lg bg-surface-800/90 border border-surface-700 text-surface-300 hover:text-surface-100 hover:bg-surface-700 disabled:opacity-30 transition-colors"
                  title="Previous Page (Left Arrow)"
                >
                  <ChevronLeft size={15} />
                </button>
                <div className="flex items-center gap-1 px-2 py-1 rounded-lg bg-surface-800/90 border border-surface-700 text-xs font-mono">
                  <span className="text-surface-100 font-medium">{currentPage}</span>
                  <span className="text-surface-500">/</span>
                  <span className="text-surface-400">{totalPages}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  disabled={currentPage >= totalPages}
                  className="p-1.5 rounded-lg bg-surface-800/90 border border-surface-700 text-surface-300 hover:text-surface-100 hover:bg-surface-700 disabled:opacity-30 transition-colors"
                  title="Next Page (Right Arrow)"
                >
                  <ChevronRight size={15} />
                </button>

                {currentPage !== citedPageNumber && citedPageNumber > 0 && (
                  <button
                    type="button"
                    onClick={handleJumpToCitedPage}
                    className="hidden sm:inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-lg bg-amber-500/15 border border-amber-500/30 text-amber-300 hover:bg-amber-500/25 transition-colors font-medium ml-1"
                    title={`Return to cited Page ${citedPageNumber}`}
                  >
                    <span>Jump to Cited Page {citedPageNumber}</span>
                  </button>
                )}
              </div>
            )}

            {/* Right: Zoom controls, Download & Close */}
            <div className="flex items-center gap-1.5">
              {isPdf && (
                <div className="hidden md:flex items-center gap-0.5 bg-surface-800/80 border border-surface-700 rounded-lg p-0.5">
                  <button
                    type="button"
                    onClick={() => setScale((s) => Math.max(0.6, s - 0.15))}
                    className="p-1 rounded text-surface-300 hover:text-surface-100 hover:bg-surface-700 transition-colors"
                    title="Zoom Out"
                  >
                    <ZoomOut size={14} />
                  </button>
                  <span className="text-[11px] font-mono font-medium text-surface-300 px-1.5 min-w-[38px] text-center">
                    {Math.round(scale * 100)}%
                  </span>
                  <button
                    type="button"
                    onClick={() => setScale((s) => Math.min(2.5, s + 0.15))}
                    className="p-1 rounded text-surface-300 hover:text-surface-100 hover:bg-surface-700 transition-colors"
                    title="Zoom In"
                  >
                    <ZoomIn size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setScale(1.15)}
                    className="p-1 rounded text-surface-400 hover:text-surface-200 hover:bg-surface-700 transition-colors text-[10px] font-medium px-1.5"
                    title="Reset Zoom"
                  >
                    Reset
                  </button>
                </div>
              )}

              {resolvedFileUrl && (
                <a
                  href={resolvedFileUrl}
                  download={fileName}
                  target="_blank"
                  rel="noreferrer"
                  className="p-1.5 rounded-lg text-surface-400 hover:text-surface-200 hover:bg-surface-800 transition-colors"
                  title="Download Document File"
                >
                  <Download size={16} />
                </a>
              )}

              <button
                type="button"
                onClick={onClose}
                className="p-1.5 rounded-lg text-surface-400 hover:text-surface-100 hover:bg-surface-800 transition-colors"
                title="Close Viewer (Esc)"
              >
                <X size={18} />
              </button>
            </div>
          </div>

          {/* ── SPLIT VIEW BODY ──────────────────────────────────────── */}
          <div className="flex-1 flex flex-col md:flex-row overflow-hidden relative">
            {/* ── LEFT PANEL: CITATION SNIPPET CARD ──────────────────── */}
            <AnimatePresence initial={false}>
              {sidebarOpen && (
                <motion.div
                  initial={{ width: 0, opacity: 0 }}
                  animate={{ width: 380, opacity: 1 }}
                  exit={{ width: 0, opacity: 0 }}
                  transition={{ duration: 0.2, ease: 'easeInOut' }}
                  className="w-full md:w-[380px] flex-shrink-0 bg-surface-900 border-r border-surface-800 flex flex-col overflow-y-auto select-text shadow-xl z-10"
                >
                  <div className="p-4 sm:p-5 space-y-4">
                    {/* Card Header */}
                    <div className="flex items-center justify-between pb-3 border-b border-surface-800">
                      <div className="flex items-center gap-2">
                        <div className="p-1.5 rounded-lg bg-primary-500/10 text-primary-400 border border-primary-500/20">
                          <Quote size={15} />
                        </div>
                        <div>
                          <h4 className="text-xs font-bold text-surface-100 tracking-wide">
                            Verified Citation Excerpt
                          </h4>
                          <p className="text-[10px] text-surface-400">
                            Exact source passage grounding the claim
                          </p>
                        </div>
                      </div>

                      {/* Multi-citation Counter on Mobile / Small */}
                      {citationsList.length > 1 && (
                        <div className="flex items-center gap-1 text-[11px] font-mono text-primary-400 bg-surface-800 px-2 py-0.5 rounded-md border border-surface-700">
                          <span>{activeIndex + 1}</span>
                          <span className="text-surface-500">/</span>
                          <span>{citationsList.length}</span>
                        </div>
                      )}
                    </div>

                    {/* Metadata summary badge */}
                    <div className="flex flex-wrap items-center gap-2">
                      <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-surface-800 border border-surface-700/80 text-xs text-surface-300 font-medium">
                        <BookOpen size={12} className="text-primary-400" />
                        <span>Target: Page {citedPageNumber}</span>
                      </div>

                      {currentCitation?.source_index && (
                        <div className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-primary-500/10 border border-primary-500/25 text-xs text-primary-400 font-semibold">
                          Source [{currentCitation.source_index}]
                        </div>
                      )}

                      {currentPage !== citedPageNumber && citedPageNumber > 0 && (
                        <button
                          type="button"
                          onClick={handleJumpToCitedPage}
                          className="inline-flex items-center gap-1 text-xs text-amber-400 hover:text-amber-300 bg-amber-500/10 hover:bg-amber-500/20 border border-amber-500/30 px-2 py-1 rounded-lg transition-colors font-medium ml-auto"
                        >
                          <span>Sync Page</span>
                          <ArrowRight size={11} />
                        </button>
                      )}
                    </div>

                    {/* Exact Cited Excerpt Box */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between text-[11px] text-surface-400 px-0.5">
                        <span className="uppercase tracking-wider font-semibold text-[10px] text-surface-400">
                          Source Quotation
                        </span>
                        <button
                          type="button"
                          onClick={handleCopyExcerpt}
                          className="inline-flex items-center gap-1 text-surface-400 hover:text-surface-200 text-[11px] transition-colors py-0.5 px-1.5 rounded hover:bg-surface-800"
                          title="Copy quoted text"
                        >
                          {copied ? (
                            <>
                              <Check size={12} className="text-emerald-400" />
                              <span className="text-emerald-400 font-medium">Copied!</span>
                            </>
                          ) : (
                            <>
                              <Copy size={12} />
                              <span>Copy Excerpt</span>
                            </>
                          )}
                        </button>
                      </div>

                      {citationExcerpt ? (
                        <div className="relative p-4 rounded-xl bg-surface-950/80 border border-surface-800/90 text-surface-200 text-xs sm:text-[13px] leading-relaxed font-sans shadow-inner group">
                          {/* Left highlight accent bar */}
                          <div className="absolute left-0 top-3 bottom-3 w-1 bg-gradient-to-b from-primary-400 to-primary-600 rounded-r" />

                          <div className="pl-2">
                            <p className="whitespace-pre-wrap select-text">
                              “
                              {expandedExcerpt || citationExcerpt.length <= 320
                                ? citationExcerpt
                                : `${citationExcerpt.slice(0, 320)}…`}
                              ”
                            </p>

                            {citationExcerpt.length > 320 && (
                              <button
                                type="button"
                                onClick={() => setExpandedExcerpt((v) => !v)}
                                className="mt-2 text-[11px] font-semibold text-primary-400 hover:text-primary-300 block transition-colors"
                              >
                                {expandedExcerpt ? 'Show less' : 'Show complete excerpt'}
                              </button>
                            )}
                          </div>
                        </div>
                      ) : (
                        <div className="p-4 rounded-xl bg-surface-950/60 border border-surface-800 text-surface-500 text-xs italic">
                          No direct excerpt text available for this citation. Refer to Page {citedPageNumber} directly.
                        </div>
                      )}
                    </div>

                    {/* Multi-citation Navigation List (if multiple citations) */}
                    {citationsList.length > 1 && (
                      <div className="space-y-2 pt-2 border-t border-surface-800">
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-surface-400 flex items-center gap-1.5">
                            <Layers size={11} />
                            All Citations In This Response ({citationsList.length})
                          </span>
                        </div>

                        <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                          {citationsList.map((item, idx) => {
                            const isSelected = idx === activeIndex
                            const itemPage = item.page_number || item.page || 1
                            const itemExcerpt = item.source_text || item.text_preview || ''
                            return (
                              <button
                                key={`cit-${idx}`}
                                type="button"
                                onClick={() => setActiveIndex(idx)}
                                className={`w-full text-left p-2.5 rounded-xl border transition-all text-xs flex items-start gap-2 ${
                                  isSelected
                                    ? 'bg-primary-500/10 border-primary-500/40 text-primary-200 shadow-sm'
                                    : 'bg-surface-950/50 hover:bg-surface-800/60 border-surface-800/80 text-surface-400 hover:text-surface-200'
                                }`}
                              >
                                <span
                                  className={`text-[10px] font-mono px-1.5 py-0.5 rounded font-bold flex-shrink-0 mt-0.5 ${
                                    isSelected
                                      ? 'bg-primary-500/20 text-primary-300 border border-primary-500/30'
                                      : 'bg-surface-800 text-surface-400'
                                  }`}
                                >
                                  {idx + 1}
                                </span>
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center justify-between text-[11px] font-semibold truncate">
                                    <span className="truncate">{item.file_name || fileName}</span>
                                    <span className="text-[10px] font-mono opacity-80 ml-1 flex-shrink-0">
                                      p.{itemPage}
                                    </span>
                                  </div>
                                  {itemExcerpt && (
                                    <p className="text-[11px] text-surface-500 truncate mt-0.5 font-normal">
                                      {itemExcerpt}
                                    </p>
                                  )}
                                </div>
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    )}

                    {/* Grounding notice */}
                    <div className="p-3 rounded-xl bg-surface-950/60 border border-surface-800/80 text-[11px] text-surface-400 flex items-start gap-2">
                      <Sparkles size={13} className="text-primary-400 flex-shrink-0 mt-0.5" />
                      <p className="leading-relaxed">
                        This excerpt is retrieved from verified document chunks and confirmed against original PDF text.
                      </p>
                    </div>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>

            {/* ── RIGHT PANEL: PDF CANVAS / VIEWER ───────────────────── */}
            <div
              ref={containerRef}
              className="flex-1 overflow-auto bg-surface-950 p-4 sm:p-6 flex items-start justify-center relative select-text"
            >
              {/* Loading State */}
              {loading && (
                <div className="flex flex-col items-center justify-center my-auto py-24 text-surface-400">
                  <Loader2 size={36} className="animate-spin text-primary-400 mb-3" />
                  <p className="text-sm font-medium text-surface-200">Loading document...</p>
                  <p className="text-xs text-surface-500 mt-1">Navigating to Page {citedPageNumber}...</p>
                </div>
              )}

              {/* Error State */}
              {!loading && error && (
                <div className="max-w-md my-auto p-6 bg-red-500/10 border border-red-500/20 rounded-2xl text-center">
                  <AlertCircle size={32} className="text-red-400 mx-auto mb-3" />
                  <h4 className="text-sm font-bold text-red-300 mb-1">Unable to Display Document</h4>
                  <p className="text-xs text-red-400/90 leading-relaxed mb-4">{error}</p>
                  {resolvedFileUrl && (
                    <a
                      href={resolvedFileUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-red-500/20 hover:bg-red-500/30 text-red-200 text-xs font-semibold rounded-lg transition-colors"
                    >
                      <Download size={13} />
                      Download File Directly
                    </a>
                  )}
                </div>
              )}

              {/* Non-PDF Fallback */}
              {!loading && !error && !isPdf && (
                <div className="max-w-lg my-auto p-6 bg-surface-900 border border-surface-800 rounded-2xl text-center">
                  <FileText size={36} className="text-primary-400 mx-auto mb-3" />
                  <h4 className="text-base font-bold text-surface-100 mb-1">{fileName}</h4>
                  <p className="text-xs text-surface-400 leading-relaxed mb-4">
                    Visual page rendering is optimized for PDF documents. The full cited source excerpt is displayed in
                    the Citation Snippet Card on the left.
                  </p>
                  {resolvedFileUrl && (
                    <a
                      href={resolvedFileUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 px-4 py-2 bg-primary-500 hover:bg-primary-600 text-surface-950 text-xs font-bold rounded-xl transition-colors shadow-lg"
                    >
                      <Download size={14} />
                      Download Document
                    </a>
                  )}
                </div>
              )}

              {/* PDF Canvas Viewport */}
              {!loading && !error && isPdf && (
                <div
                  className="relative bg-white shadow-2xl rounded-sm transition-all duration-150 my-auto"
                  style={{
                    minWidth: canvasRef.current?.style.width || '300px',
                    minHeight: canvasRef.current?.style.height || '400px',
                  }}
                >
                  {/* Clean PDF Canvas Layer */}
                  <canvas ref={canvasRef} className="block rounded-sm" />

                  {/* Clean Selectable Text Layer (Native cursor selection, no noisy DOM highlights) */}
                  <div ref={textLayerRef} className="textLayer" />
                </div>
              )}
            </div>
          </div>
        </motion.div>
      </div>
    </AnimatePresence>
  )
}
