/**
 * src/pages/Compare/ComparePage.jsx
 * ─────────────────────────────────────────────────────────────
 * Complete Document Comparison Interface.
 * Allows comparing two authorized documents (Document A vs Document B)
 * with executive summary, similarities, differences, additions,
 * omissions, changed facts/figures/dates, and evidence-grounded citations.
 * ─────────────────────────────────────────────────────────────
 */

import { useState, useEffect, useMemo } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import {
  GitCompare, ArrowRightLeft, FileText, CheckCircle2, AlertTriangle,
  Sparkles, Loader2, BookOpen, Clock, ShieldCheck, HelpCircle,
  PlusCircle, MinusCircle, Layers, ArrowUpRight, RefreshCw, X
} from 'lucide-react'

import { useAuth } from '../../context/AuthContext'
import { listDocuments } from '../../services/documentService'
import { compareDocuments } from '../../services/comparisonService'
import { PDFCitationViewerModal } from '../../components/documents/PDFCitationViewerModal'
import { Card, CardBody, CardHeader } from '../../components/ui/Card'
import { Button } from '../../components/ui/Button'

const API_BASE_URL =
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL?.replace(/\/api\/?$/, '') ||
  'http://127.0.0.1:8000'

export function ComparePage() {
  const { user } = useAuth()

  // Document selection
  const [availableDocs, setAvailableDocs] = useState([])
  const [loadingDocs, setLoadingDocs] = useState(true)
  const [docAId, setDocAId] = useState('')
  const [docBId, setDocBId] = useState('')

  // Comparison execution
  const [isComparing, setIsComparing] = useState(false)
  const [comparisonResult, setComparisonResult] = useState(null)
  const [error, setError] = useState(null)

  // Citation modal
  const [selectedCitation, setSelectedCitation] = useState(null)

  // Active filter tab for findings
  const [activeTab, setActiveTab] = useState('all')

  // Load user's accessible documents
  useEffect(() => {
    async function loadDocs() {
      if (!user?.id) return
      setLoadingDocs(true)
      try {
        let docsList = []

        // 1. Fetch via backend API to include both company and workspace documents
        try {
          const res = await fetch(
            `${API_BASE_URL}/api/documents?user_id=${encodeURIComponent(user.id)}&scope=both&page_size=200`
          )
          if (res.ok) {
            const json = await res.json()
            if (Array.isArray(json.documents) && json.documents.length > 0) {
              docsList = json.documents
            }
          }
        } catch (apiErr) {
          console.warn('[ComparePage] Backend documents fetch notice:', apiErr)
        }

        // 2. Fallback to Supabase listDocuments if API didn't return documents
        if (docsList.length === 0) {
          const res = await listDocuments(user.id)
          docsList = Array.isArray(res) ? res : res?.data || []
        }

        const sorted = [...docsList].sort((a, b) =>
          (a.file_name || '').localeCompare(b.file_name || '')
        )
        setAvailableDocs(sorted)

        if (sorted.length >= 2) {
          setDocAId(sorted[0].id)
          setDocBId(sorted[1].id)
        } else if (sorted.length === 1) {
          setDocAId(sorted[0].id)
        }
      } catch (err) {
        console.error('[ComparePage] Failed to load documents for comparison:', err)
      } finally {
        setLoadingDocs(false)
      }
    }
    loadDocs()
  }, [user?.id])

  const selectedDocA = useMemo(
    () => availableDocs.find((d) => d.id === docAId) || null,
    [availableDocs, docAId]
  )

  const selectedDocB = useMemo(
    () => availableDocs.find((d) => d.id === docBId) || null,
    [availableDocs, docBId]
  )

  const handleSwap = () => {
    const temp = docAId
    setDocAId(docBId)
    setDocBId(temp)
    if (comparisonResult) {
      setComparisonResult(null)
    }
  }

  const handleCompare = async () => {
    if (!docAId || !docBId) {
      setError('Please select two documents to compare.')
      return
    }
    if (docAId === docBId) {
      setError('Cannot compare a document with itself. Please select two distinct documents.')
      return
    }

    setIsComparing(true)
    setError(null)
    try {
      const result = await compareDocuments(docAId, docBId, user?.id)
      setComparisonResult(result)
    } catch (err) {
      setError(err.message || 'Comparison failed. Please check backend connection.')
    } finally {
      setIsComparing(false)
    }
  }

  const handleOpenCitation = (ev) => {
    if (!ev) return

    // Collect all evidence items from current comparisonResult for multi-citation navigation
    const allEvidence = []
    if (comparisonResult) {
      if (comparisonResult.changed_facts) {
        comparisonResult.changed_facts.forEach((f) => {
          if (f.evidence_a) allEvidence.push(f.evidence_a)
          if (f.evidence_b) allEvidence.push(f.evidence_b)
        })
      }
      if (comparisonResult.differences) {
        comparisonResult.differences.forEach((d) => {
          if (d.evidence_a) allEvidence.push(d.evidence_a)
          if (d.evidence_b) allEvidence.push(d.evidence_b)
        })
      }
      if (comparisonResult.similarities) {
        comparisonResult.similarities.forEach((s) => {
          if (s.evidence_a) allEvidence.push(s.evidence_a)
          if (s.evidence_b) allEvidence.push(s.evidence_b)
        })
      }
      if (comparisonResult.added_in_b) {
        comparisonResult.added_in_b.forEach((a) => {
          if (a.evidence_b) allEvidence.push(a.evidence_b)
        })
      }
      if (comparisonResult.absent_in_b) {
        comparisonResult.absent_in_b.forEach((r) => {
          if (r.evidence_a) allEvidence.push(r.evidence_a)
        })
      }
    }

    const uniqueEvidence = []
    const seen = new Set()
    for (const item of allEvidence) {
      const key = `${item.document_id}-${item.page_number}-${(item.text_preview || '').slice(0, 40)}`
      if (!seen.has(key)) {
        seen.add(key)
        uniqueEvidence.push({
          document_id: item.document_id,
          file_name: item.file_name,
          page_number: item.page_number || 1,
          page: item.page_number || 1,
          source_text: item.text_preview,
          text_preview: item.text_preview,
        })
      }
    }

    setSelectedCitation({
      document_id: ev.document_id,
      file_name: ev.file_name,
      page_number: ev.page_number || 1,
      page: ev.page_number || 1,
      source_text: ev.text_preview,
      text_preview: ev.text_preview,
      all_citations: uniqueEvidence.length > 0 ? uniqueEvidence : undefined,
    })
  }

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      {/* Page Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-surface-200 dark:border-surface-700/60 pb-6">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-primary-500/10 text-primary-400 border border-primary-500/20">
              <GitCompare size={22} />
            </div>
            <h1 className="text-2xl font-bold text-surface-900 dark:text-surface-100">
              Document Comparison
            </h1>
          </div>
          <p className="mt-1.5 text-sm text-surface-500 max-w-2xl">
            Select two authorized documents to generate an evidence-grounded comparison of similarities, key differences, added or removed clauses, and changed obligations.
          </p>
        </div>
      </div>

      {/* Document Selection Card */}
      <Card className="border border-surface-200 dark:border-surface-700/60 shadow-xs">
        <CardBody className="p-6">
          <div className="grid grid-cols-1 lg:grid-cols-11 gap-4 items-center">
            {/* Document A Selector */}
            <div className="lg:col-span-5 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold tracking-wider uppercase text-blue-500 flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-blue-500" />
                  Document A (Baseline)
                </span>
                {selectedDocA && (
                  <span className="text-[11px] px-2 py-0.5 rounded-full bg-surface-200/80 dark:bg-surface-700 text-surface-600 dark:text-surface-300 font-medium">
                    {selectedDocA.scope || 'workspace'} · {selectedDocA.category || 'General'}
                  </span>
                )}
              </div>
              <div className="relative">
                <select
                  value={docAId}
                  onChange={(e) => setDocAId(e.target.value)}
                  disabled={loadingDocs || isComparing}
                  className="w-full pl-3 pr-8 py-2.5 rounded-xl text-sm font-medium bg-surface-50 dark:bg-surface-800 border border-surface-300/80 dark:border-surface-700 text-surface-900 dark:text-surface-100 focus:outline-none focus:ring-2 focus:ring-primary-500 transition-all cursor-pointer"
                >
                  <option value="" disabled className="bg-surface-50 dark:bg-surface-800 text-surface-400">
                    {loadingDocs ? 'Loading documents…' : 'Select Document A…'}
                  </option>
                  {availableDocs.map((doc) => (
                    <option
                      key={`a-${doc.id}`}
                      value={doc.id}
                      disabled={doc.id === docBId}
                      className="bg-surface-50 dark:bg-surface-800 text-surface-900 dark:text-surface-100"
                    >
                      {doc.file_name} [{doc.scope || 'workspace'}] {doc.id === docBId ? ' (Selected as Doc B)' : ''}
                    </option>
                  ))}
                </select>
              </div>
              {selectedDocA && (
                <div className="text-xs text-surface-500 flex items-center gap-2 pt-0.5">
                  <FileText size={13} className="text-surface-400" />
                  <span className="truncate">{selectedDocA.file_name}</span>
                  <span>·</span>
                  <span className="uppercase">{selectedDocA.file_type || 'PDF'}</span>
                </div>
              )}
            </div>

            {/* Swap Button */}
            <div className="lg:col-span-1 flex justify-center py-2 lg:py-0">
              <button
                type="button"
                onClick={handleSwap}
                disabled={isComparing || !docAId || !docBId}
                title="Swap Document A and Document B"
                className="p-2.5 rounded-xl border border-surface-300/80 dark:border-surface-700 bg-surface-100/80 dark:bg-surface-800 hover:bg-surface-200 dark:hover:bg-surface-700 text-surface-600 dark:text-surface-300 hover:text-primary-400 transition-all shadow-xs hover:scale-105 active:scale-95 disabled:opacity-40 disabled:pointer-events-none"
              >
                <ArrowRightLeft size={16} />
              </button>
            </div>

            {/* Document B Selector */}
            <div className="lg:col-span-5 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold tracking-wider uppercase text-emerald-500 flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-emerald-500" />
                  Document B (Compared Version)
                </span>
                {selectedDocB && (
                  <span className="text-[11px] px-2 py-0.5 rounded-full bg-surface-200/80 dark:bg-surface-700 text-surface-600 dark:text-surface-300 font-medium">
                    {selectedDocB.scope || 'workspace'} · {selectedDocB.category || 'General'}
                  </span>
                )}
              </div>
              <div className="relative">
                <select
                  value={docBId}
                  onChange={(e) => setDocBId(e.target.value)}
                  disabled={loadingDocs || isComparing}
                  className="w-full pl-3 pr-8 py-2.5 rounded-xl text-sm font-medium bg-surface-50 dark:bg-surface-800 border border-surface-300/80 dark:border-surface-700 text-surface-900 dark:text-surface-100 focus:outline-none focus:ring-2 focus:ring-primary-500 transition-all cursor-pointer"
                >
                  <option value="" disabled className="bg-surface-50 dark:bg-surface-800 text-surface-400">
                    {loadingDocs ? 'Loading documents…' : 'Select Document B…'}
                  </option>
                  {availableDocs.map((doc) => (
                    <option
                      key={`b-${doc.id}`}
                      value={doc.id}
                      disabled={doc.id === docAId}
                      className="bg-surface-50 dark:bg-surface-800 text-surface-900 dark:text-surface-100"
                    >
                      {doc.file_name} [{doc.scope || 'workspace'}] {doc.id === docAId ? ' (Selected as Doc A)' : ''}
                    </option>
                  ))}
                </select>
              </div>
              {selectedDocB && (
                <div className="text-xs text-surface-500 flex items-center gap-2 pt-0.5">
                  <FileText size={13} className="text-surface-400" />
                  <span className="truncate">{selectedDocB.file_name}</span>
                  <span>·</span>
                  <span className="uppercase">{selectedDocB.file_type || 'PDF'}</span>
                </div>
              )}
            </div>
          </div>

          {/* Action Row */}
          <div className="mt-6 pt-5 border-t border-surface-200 dark:border-surface-700/60 flex flex-col sm:flex-row items-center justify-between gap-4">
            <div className="text-xs text-surface-500">
              {availableDocs.length < 2 && !loadingDocs ? (
                <span className="text-amber-500 flex items-center gap-1.5 font-medium">
                  <AlertTriangle size={13} />
                  At least two uploaded documents are required to perform a comparison.
                </span>
              ) : docAId && docBId && docAId === docBId ? (
                <span className="text-red-400 flex items-center gap-1.5 font-medium">
                  <AlertTriangle size={13} />
                  Please select two different documents.
                </span>
              ) : (
                <span>Both documents will be verified with claim-level passage citations.</span>
              )}
            </div>

            <Button
              onClick={handleCompare}
              disabled={isComparing || !docAId || !docBId || docAId === docBId}
              className="w-full sm:w-auto px-6 py-2.5 rounded-xl font-semibold shadow-sm flex items-center justify-center gap-2"
            >
              {isComparing ? (
                <>
                  <Loader2 size={16} className="animate-spin" />
                  <span>Analyzing & Comparing…</span>
                </>
              ) : (
                <>
                  <Sparkles size={16} />
                  <span>Compare Documents</span>
                </>
              )}
            </Button>
          </div>
        </CardBody>
      </Card>

      {/* Error Banner */}
      <AnimatePresence>
        {error && (
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            className="p-4 rounded-xl bg-red-500/10 border border-red-500/25 flex items-start justify-between gap-3 text-sm text-red-400"
          >
            <div className="flex items-start gap-2.5">
              <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Comparison could not be completed</p>
                <p className="text-xs text-red-400/90 mt-0.5">{error}</p>
              </div>
            </div>
            <button
              onClick={() => setError(null)}
              className="text-red-400 hover:text-red-300 p-1"
            >
              <X size={16} />
            </button>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Comparison Loading Skeleton */}
      {isComparing && (
        <Card className="border border-surface-200 dark:border-surface-700/60">
          <CardBody className="p-10 text-center space-y-4">
            <motion.div
              animate={{ rotate: 360 }}
              transition={{ duration: 1.5, repeat: Infinity, ease: 'linear' }}
              className="w-12 h-12 rounded-2xl bg-primary-500/10 border border-primary-500/20 text-primary-400 flex items-center justify-center mx-auto"
            >
              <Loader2 size={24} />
            </motion.div>
            <div>
              <h3 className="text-base font-semibold text-surface-900 dark:text-surface-100">
                Running Evidence-Grounded Comparison
              </h3>
              <p className="text-xs text-surface-500 mt-1 max-w-md mx-auto">
                Comparing sections, extracting numbers, checking dates and obligations, and verifying cited passages across both documents…
              </p>
            </div>
            <div className="max-w-md mx-auto space-y-2 pt-2">
              <div className="h-2 bg-surface-200 dark:bg-surface-700 rounded-full animate-pulse" />
              <div className="h-2 bg-surface-200 dark:bg-surface-700 rounded-full animate-pulse w-3/4 mx-auto" />
            </div>
          </CardBody>
        </Card>
      )}

      {/* Comparison Results */}
      {comparisonResult && !isComparing && (
        <div className="space-y-6">
          {/* Executive Overview Banner */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-4 rounded-2xl bg-blue-500/5 border border-blue-500/20 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <span className="w-8 h-8 rounded-xl bg-blue-500/15 text-blue-400 font-bold flex items-center justify-center text-xs">
                  A
                </span>
                <div>
                  <span className="text-[11px] font-bold uppercase tracking-wider text-blue-400">Baseline Document</span>
                  <p className="text-sm font-semibold text-surface-900 dark:text-surface-100 truncate max-w-xs">
                    {comparisonResult.document_a.file_name}
                  </p>
                </div>
              </div>
              <span className="text-xs text-surface-500">
                {comparisonResult.document_a.total_chunks} chunks
              </span>
            </div>

            <div className="p-4 rounded-2xl bg-emerald-500/5 border border-emerald-500/20 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <span className="w-8 h-8 rounded-xl bg-emerald-500/15 text-emerald-400 font-bold flex items-center justify-center text-xs">
                  B
                </span>
                <div>
                  <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-400">Compared Version</span>
                  <p className="text-sm font-semibold text-surface-900 dark:text-surface-100 truncate max-w-xs">
                    {comparisonResult.document_b.file_name}
                  </p>
                </div>
              </div>
              <span className="text-xs text-surface-500">
                {comparisonResult.document_b.total_chunks} chunks
              </span>
            </div>
          </div>

          {/* Executive Summary Card */}
          <Card className="border border-surface-200 dark:border-surface-700/60 shadow-xs">
            <CardHeader className="border-b border-surface-200 dark:border-surface-700/60 px-6 py-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Sparkles size={16} className="text-primary-400" />
                <h2 className="text-sm font-bold text-surface-900 dark:text-surface-100">
                  Executive Summary
                </h2>
              </div>
              {comparisonResult.processing_time_ms > 0 && (
                <span className="text-[11px] text-surface-400 flex items-center gap-1">
                  <Clock size={12} />
                  {(comparisonResult.processing_time_ms / 1000).toFixed(2)}s
                </span>
              )}
            </CardHeader>
            <CardBody className="p-6">
              <p className="text-sm text-surface-700 dark:text-surface-300 leading-relaxed whitespace-pre-line">
                {comparisonResult.executive_summary || 'No summary available.'}
              </p>
            </CardBody>
          </Card>

          {/* Changed Facts, Figures, & Obligations (High Priority Card) */}
          {comparisonResult.changed_facts?.length > 0 && (
            <Card className="border border-surface-200 dark:border-surface-700/60 shadow-xs">
              <CardHeader className="border-b border-surface-200 dark:border-surface-700/60 px-6 py-4 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <ShieldCheck size={16} className="text-amber-400" />
                  <h2 className="text-sm font-bold text-surface-900 dark:text-surface-100">
                    Changed Facts, Figures, Dates & Obligations
                  </h2>
                </div>
                <span className="text-xs px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-400 font-semibold border border-amber-500/20">
                  {comparisonResult.changed_facts.length} change{comparisonResult.changed_facts.length !== 1 ? 's' : ''} detected
                </span>
              </CardHeader>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-surface-100/70 dark:bg-surface-800/60 border-b border-surface-200 dark:border-surface-700/60">
                      <th className="px-5 py-3 font-semibold text-surface-700 dark:text-surface-300">Topic & Aspect</th>
                      <th className="px-5 py-3 font-semibold text-blue-400">Document A Value</th>
                      <th className="px-5 py-3 font-semibold text-emerald-400">Document B Value</th>
                      <th className="px-5 py-3 font-semibold text-surface-700 dark:text-surface-300">Category</th>
                      <th className="px-5 py-3 font-semibold text-surface-700 dark:text-surface-300 text-right">Evidence Citations</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surface-200 dark:divide-surface-700/40">
                    {comparisonResult.changed_facts.map((fact, idx) => (
                      <tr key={`fact-${idx}`} className="hover:bg-surface-100/50 dark:hover:bg-surface-800/30 transition-colors">
                        <td className="px-5 py-3.5 align-top">
                          <p className="font-bold text-surface-900 dark:text-surface-100">{fact.topic}</p>
                          <p className="text-[11px] text-surface-500 mt-0.5">{fact.aspect}</p>
                        </td>
                        <td className="px-5 py-3.5 align-top font-mono font-medium text-surface-800 dark:text-surface-200">
                          {fact.doc_a_value}
                        </td>
                        <td className="px-5 py-3.5 align-top font-mono font-semibold text-emerald-600 dark:text-emerald-400">
                          {fact.doc_b_value}
                        </td>
                        <td className="px-5 py-3.5 align-top">
                          <span className="inline-block text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 rounded bg-surface-200 dark:bg-surface-700 text-surface-600 dark:text-surface-300">
                            {fact.change_type}
                          </span>
                        </td>
                        <td className="px-5 py-3.5 align-top text-right space-y-1">
                          {fact.evidence_a && (
                            <div>
                              <button
                                type="button"
                                onClick={() => handleOpenCitation(fact.evidence_a)}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-blue-500/10 text-blue-400 hover:bg-blue-500/20 border border-blue-500/25 transition-all"
                                title={fact.evidence_a.text_preview}
                              >
                                <BookOpen size={10} />
                                <span>Doc A p.{fact.evidence_a.page_number}</span>
                              </button>
                            </div>
                          )}
                          {fact.evidence_b && (
                            <div>
                              <button
                                type="button"
                                onClick={() => handleOpenCitation(fact.evidence_b)}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20 border border-emerald-500/25 transition-all"
                                title={fact.evidence_b.text_preview}
                              >
                                <BookOpen size={10} />
                                <span>Doc B p.{fact.evidence_b.page_number}</span>
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {/* Granular Findings Tabs & Cards */}
          <div className="space-y-4">
            <div className="flex items-center gap-2 border-b border-surface-200 dark:border-surface-700/60 pb-2 overflow-x-auto">
              {[
                { id: 'all', label: 'All Findings' },
                { id: 'diff', label: `Differences (${comparisonResult.differences?.length || 0})` },
                { id: 'similar', label: `Similarities (${comparisonResult.similarities?.length || 0})` },
                { id: 'added', label: `Added in B (${comparisonResult.added_in_b?.length || 0})` },
                { id: 'absent', label: `Absent in B (${comparisonResult.absent_in_b?.length || 0})` },
              ].map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold whitespace-nowrap transition-all ${
                    activeTab === tab.id
                      ? 'bg-primary-600 text-white shadow-xs'
                      : 'text-surface-600 dark:text-surface-400 hover:bg-surface-200/60 dark:hover:bg-surface-800'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Differences List */}
            {(activeTab === 'all' || activeTab === 'diff') && comparisonResult.differences?.length > 0 && (
              <div className="space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-amber-500 flex items-center gap-1.5">
                  <AlertTriangle size={13} />
                  Key Differences
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {comparisonResult.differences.map((item, i) => (
                    <Card key={`diff-${i}`} className="border border-surface-200 dark:border-surface-700/60 shadow-xs">
                      <CardBody className="p-4 space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <h4 className="text-sm font-semibold text-surface-900 dark:text-surface-100">
                            {item.title}
                          </h4>
                          {item.category && (
                            <span className="text-[10px] font-medium px-2 py-0.5 rounded bg-surface-200 dark:bg-surface-700 text-surface-600 dark:text-surface-300">
                              {item.category}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-surface-600 dark:text-surface-400 leading-relaxed">
                          {item.description}
                        </p>
                        <div className="pt-2 flex flex-wrap items-center gap-2 border-t border-surface-200/60 dark:border-surface-700/40">
                          {item.evidence_a && (
                            <button
                              type="button"
                              onClick={() => handleOpenCitation(item.evidence_a)}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-blue-500/10 text-blue-400 hover:bg-blue-500/20 border border-blue-500/20 transition-colors"
                            >
                              <BookOpen size={10} />
                              Doc A p.{item.evidence_a.page_number}
                            </button>
                          )}
                          {item.evidence_b && (
                            <button
                              type="button"
                              onClick={() => handleOpenCitation(item.evidence_b)}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20 border border-emerald-500/20 transition-colors"
                            >
                              <BookOpen size={10} />
                              Doc B p.{item.evidence_b.page_number}
                            </button>
                          )}
                        </div>
                      </CardBody>
                    </Card>
                  ))}
                </div>
              </div>
            )}

            {/* Added in Document B */}
            {(activeTab === 'all' || activeTab === 'added') && comparisonResult.added_in_b?.length > 0 && (
              <div className="space-y-3 pt-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-emerald-500 flex items-center gap-1.5">
                  <PlusCircle size={13} />
                  Added in Document B (Not Present in Document A)
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {comparisonResult.added_in_b.map((item, i) => (
                    <Card key={`add-${i}`} className="border border-emerald-500/20 bg-emerald-500/5 shadow-xs">
                      <CardBody className="p-4 space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <h4 className="text-sm font-semibold text-emerald-400">
                            {item.title}
                          </h4>
                          {item.category && (
                            <span className="text-[10px] font-medium px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300">
                              {item.category}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-surface-600 dark:text-surface-300 leading-relaxed">
                          {item.description}
                        </p>
                        {item.evidence_b && (
                          <div className="pt-2 border-t border-emerald-500/15">
                            <button
                              type="button"
                              onClick={() => handleOpenCitation(item.evidence_b)}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25 border border-emerald-500/20 transition-colors"
                            >
                              <BookOpen size={10} />
                              Doc B p.{item.evidence_b.page_number}
                            </button>
                          </div>
                        )}
                      </CardBody>
                    </Card>
                  ))}
                </div>
              </div>
            )}

            {/* Content Present in A but Absent from B */}
            {(activeTab === 'all' || activeTab === 'absent') && comparisonResult.absent_in_b?.length > 0 && (
              <div className="space-y-3 pt-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-rose-500 flex items-center gap-1.5">
                  <MinusCircle size={13} />
                  Present in Document A (Omitted / Absent from Document B)
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {comparisonResult.absent_in_b.map((item, i) => (
                    <Card key={`abs-${i}`} className="border border-rose-500/20 bg-rose-500/5 shadow-xs">
                      <CardBody className="p-4 space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <h4 className="text-sm font-semibold text-rose-400">
                            {item.title}
                          </h4>
                          {item.category && (
                            <span className="text-[10px] font-medium px-2 py-0.5 rounded bg-rose-500/15 text-rose-300">
                              {item.category}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-surface-600 dark:text-surface-300 leading-relaxed">
                          {item.description}
                        </p>
                        {item.evidence_a && (
                          <div className="pt-2 border-t border-rose-500/15">
                            <button
                              type="button"
                              onClick={() => handleOpenCitation(item.evidence_a)}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-rose-500/15 text-rose-300 hover:bg-rose-500/25 border border-rose-500/20 transition-colors"
                            >
                              <BookOpen size={10} />
                              Doc A p.{item.evidence_a.page_number}
                            </button>
                          </div>
                        )}
                      </CardBody>
                    </Card>
                  ))}
                </div>
              </div>
            )}

            {/* Key Similarities */}
            {(activeTab === 'all' || activeTab === 'similar') && comparisonResult.similarities?.length > 0 && (
              <div className="space-y-3 pt-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-blue-500 flex items-center gap-1.5">
                  <CheckCircle2 size={13} />
                  Key Similarities
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {comparisonResult.similarities.map((item, i) => (
                    <Card key={`sim-${i}`} className="border border-surface-200 dark:border-surface-700/60 shadow-xs">
                      <CardBody className="p-4 space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <h4 className="text-sm font-semibold text-surface-900 dark:text-surface-100">
                            {item.title}
                          </h4>
                          {item.category && (
                            <span className="text-[10px] font-medium px-2 py-0.5 rounded bg-surface-200 dark:bg-surface-700 text-surface-600 dark:text-surface-300">
                              {item.category}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-surface-600 dark:text-surface-400 leading-relaxed">
                          {item.description}
                        </p>
                        <div className="pt-2 flex flex-wrap items-center gap-2 border-t border-surface-200/60 dark:border-surface-700/40">
                          {item.evidence_a && (
                            <button
                              type="button"
                              onClick={() => handleOpenCitation(item.evidence_a)}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-blue-500/10 text-blue-400 hover:bg-blue-500/20 border border-blue-500/20 transition-colors"
                            >
                              <BookOpen size={10} />
                              Doc A p.{item.evidence_a.page_number}
                            </button>
                          )}
                          {item.evidence_b && (
                            <button
                              type="button"
                              onClick={() => handleOpenCitation(item.evidence_b)}
                              className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20 border border-emerald-500/20 transition-colors"
                            >
                              <BookOpen size={10} />
                              Doc B p.{item.evidence_b.page_number}
                            </button>
                          )}
                        </div>
                      </CardBody>
                    </Card>
                  ))}
                </div>
              </div>
            )}

            {/* Unreliable / Uncertain Sections */}
            {comparisonResult.unreliable_sections?.length > 0 && (
              <div className="space-y-3 pt-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-surface-400 flex items-center gap-1.5">
                  <HelpCircle size={13} />
                  Uncertain or Unverified Sections
                </h3>
                <div className="space-y-2">
                  {comparisonResult.unreliable_sections.map((sec, i) => (
                    <div
                      key={`unrel-${i}`}
                      className="p-3 rounded-xl bg-surface-100 dark:bg-surface-800/60 border border-surface-200 dark:border-surface-700 text-xs text-surface-600 dark:text-surface-400"
                    >
                      <span className="font-semibold text-surface-800 dark:text-surface-200">{sec.title}: </span>
                      {sec.description}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Calibrated Legal Disclaimer Banner */}
          <div className="p-4 rounded-xl bg-surface-100 dark:bg-surface-800/40 border border-surface-200 dark:border-surface-700/60 flex items-start gap-2.5 text-xs text-surface-500">
            <ShieldCheck size={16} className="text-surface-400 flex-shrink-0 mt-0.5" />
            <p className="leading-relaxed">
              {comparisonResult.disclaimer}
            </p>
          </div>
        </div>
      )}

      {/* PDF Citation Source Viewer Modal */}
      <PDFCitationViewerModal
        citation={selectedCitation}
        userId={user?.id}
        onClose={() => setSelectedCitation(null)}
      />
    </div>
  )
}
