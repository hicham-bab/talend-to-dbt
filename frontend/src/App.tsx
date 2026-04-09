import React, { useState } from 'react'
import GraphView from './components/GraphView'
import ProgressLog from './components/ProgressLog'
import UploadForm from './components/UploadForm'
import CostSummary from './components/CostSummary'
import 'reactflow/dist/style.css'

export interface NodeData {
  id: string
  data: {
    label: string
    layer: string
    confidence: number
    component_type: string
    job_name: string
    db_table: string | null
    in_degree: number
    out_degree: number
    upstream: string[]
    downstream: string[]
  }
  position: { x: number; y: number }
  type: string
}

export interface Edge {
  id: string
  source: string
  target: string
  animated: boolean
}

export interface AnalyzeResult {
  nodes: NodeData[]
  edges: Edge[]
  stats: Record<string, number | string | boolean>
}

export interface LogEntry {
  level: string
  message: string
  ts: number
}

type Phase = 'upload' | 'analyzing' | 'analyzed' | 'generating' | 'done'

const LAYER_COLORS: Record<string, string> = {
  source: '#ef4444',
  staging: '#f59e0b',
  intermediate: '#3b82f6',
  mart: '#22c55e',
}

export default function App() {
  const [phase, setPhase] = useState<Phase>('upload')
  const [result, setResult] = useState<AnalyzeResult | null>(null)
  const [selectedNode, setSelectedNode] = useState<NodeData | null>(null)
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [platform, setPlatform] = useState('databricks')

  const addLog = (level: string, message: string) =>
    setLogs(prev => [...prev, { level, message, ts: Date.now() }])

  async function handleUploadAndAnalyze(file: File, selectedPlatform: string) {
    setPlatform(selectedPlatform)
    setPhase('analyzing')
    setLogs([])
    setResult(null)
    addLog('step', 'Uploading Talend export...')

    // Upload
    const formData = new FormData()
    formData.append('file', file)
    const uploadResp = await fetch('/api/upload', { method: 'POST', body: formData })
    if (!uploadResp.ok) {
      addLog('error', 'Upload failed')
      setPhase('upload')
      return
    }
    addLog('info', 'Upload complete')

    // Analyze via SSE
    const resp = await fetch('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ platform: selectedPlatform }),
    })

    if (!resp.ok || !resp.body) {
      addLog('error', 'Analysis failed')
      setPhase('upload')
      return
    }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const parts = buffer.split('\n\n')
      buffer = parts.pop() ?? ''

      for (const part of parts) {
        const lines = part.split('\n')
        let event = 'message'
        let data = ''
        for (const line of lines) {
          if (line.startsWith('event: ')) event = line.slice(7)
          if (line.startsWith('data: ')) data = line.slice(6)
        }
        if (!data) continue
        try {
          const parsed = JSON.parse(data)
          if (event === 'log') addLog(parsed.level, parsed.message)
          else if (event === 'done') {
            setResult({ nodes: parsed.nodes, edges: parsed.edges, stats: parsed.stats })
            setPhase('analyzed')
            addLog('info', `Analysis complete: ${parsed.stats.nodes} nodes`)
          }
          else if (event === 'error') { addLog('error', parsed.message); setPhase('upload') }
        } catch {}
      }
    }
  }

  async function handleGenerate() {
    setPhase('generating')
    setLogs([])
    addLog('step', 'Generating dbt project...')

    const es = new EventSource(`/api/generate?platform=${platform}`)
    es.addEventListener('log', (e: MessageEvent) => {
      const data = JSON.parse(e.data)
      addLog(data.level, data.message)
    })
    es.addEventListener('done', (e: MessageEvent) => {
      const data = JSON.parse(e.data)
      setPhase('done')
      es.close()
      addLog('info', `Done! ${data.stats.generated} models generated`)
    })
    es.addEventListener('error', () => { es.close() })
  }

  async function handleDownload() {
    const resp = await fetch('/api/download')
    if (!resp.ok) return
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'dbt_project.zip'
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div style={styles.app}>
      <header style={styles.header}>
        <span style={styles.logo}>talend-to-dbt</span>
        <span style={styles.badge}>Migration Agent</span>
        {result && (
          <span style={{ color: '#94a3b8', fontSize: 13 }}>
            {result.stats.jobs} jobs | {result.stats.models_to_generate} models | {platform}
          </span>
        )}
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          {phase === 'analyzed' && (
            <button onClick={handleGenerate} style={btnStyle('#7c6ef5')}>
              Generate dbt Project
            </button>
          )}
          {phase === 'done' && (
            <>
              <button onClick={handleDownload} style={btnStyle('#22c55e')}>
                Download ZIP
              </button>
              <button onClick={() => { setPhase('upload'); setResult(null); setLogs([]) }} style={btnStyle('#64748b')}>
                New Migration
              </button>
            </>
          )}
        </div>
      </header>

      <div style={styles.graph}>
        {phase === 'upload' ? (
          <UploadForm onSubmit={handleUploadAndAnalyze} />
        ) : result ? (
          <GraphView nodes={result.nodes} edges={result.edges} onNodeClick={setSelectedNode} />
        ) : (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', color: '#4b5563' }}>
            Analyzing Talend project...
          </div>
        )}
      </div>

      <div style={styles.sidebar}>
        {selectedNode ? (
          <div style={{ padding: 16, overflowY: 'auto', flex: 1 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
              <h3 style={{ color: '#e2e8f0', fontSize: 15, margin: 0 }}>{selectedNode.data.label}</h3>
              <button onClick={() => setSelectedNode(null)} style={{ background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', fontSize: 18 }}>x</button>
            </div>
            <div style={{ display: 'grid', gap: 8, fontSize: 13, color: '#94a3b8' }}>
              <div><span style={{ color: '#64748b' }}>Layer:</span> <span style={{ color: LAYER_COLORS[selectedNode.data.layer] || '#fff' }}>{selectedNode.data.layer}</span></div>
              <div><span style={{ color: '#64748b' }}>Component:</span> {selectedNode.data.component_type}</div>
              <div><span style={{ color: '#64748b' }}>Job:</span> {selectedNode.data.job_name}</div>
              <div><span style={{ color: '#64748b' }}>Confidence:</span> {(selectedNode.data.confidence * 100).toFixed(0)}%</div>
              {selectedNode.data.db_table && <div><span style={{ color: '#64748b' }}>Table:</span> {selectedNode.data.db_table}</div>}
              <div><span style={{ color: '#64748b' }}>In/Out:</span> {selectedNode.data.in_degree} / {selectedNode.data.out_degree}</div>
            </div>
          </div>
        ) : phase === 'done' ? (
          <CostSummary platform={platform} />
        ) : (
          <ProgressLog logs={logs} phase={phase} stats={result?.stats} />
        )}
      </div>
    </div>
  )
}

const styles: Record<string, React.CSSProperties> = {
  app: { height: '100vh', display: 'grid', gridTemplateRows: 'auto 1fr', gridTemplateColumns: '1fr 380px', gridTemplateAreas: '"header header" "graph sidebar"', background: '#0f1117' },
  header: { gridArea: 'header', padding: '14px 24px', background: '#1a1d27', borderBottom: '1px solid #2d3148', display: 'flex', alignItems: 'center', gap: 16 },
  logo: { fontSize: 20, fontWeight: 700, color: '#7c6ef5', letterSpacing: '-0.5px' },
  badge: { background: '#2d3148', color: '#94a3b8', fontSize: 11, padding: '2px 8px', borderRadius: 4, fontFamily: 'monospace' },
  graph: { gridArea: 'graph', position: 'relative' as const, overflow: 'hidden' },
  sidebar: { gridArea: 'sidebar', background: '#13151f', borderLeft: '1px solid #2d3148', display: 'flex', flexDirection: 'column' as const, overflow: 'hidden' },
}

function btnStyle(bg: string): React.CSSProperties {
  return { background: bg, color: '#fff', border: 'none', borderRadius: 6, padding: '7px 16px', fontSize: 13, cursor: 'pointer', fontWeight: 600 }
}
