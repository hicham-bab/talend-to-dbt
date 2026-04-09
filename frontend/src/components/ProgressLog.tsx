import React, { useEffect, useRef } from 'react'
import type { LogEntry } from '../App'

interface Props {
  logs: LogEntry[]
  phase: string
  stats?: Record<string, number | string | boolean> | null
}

const LEVEL_COLORS: Record<string, string> = {
  step: '#7c6ef5',
  info: '#94a3b8',
  warn: '#f59e0b',
  error: '#ef4444',
  model: '#22c55e',
  classify: '#3b82f6',
  detail: '#4b5563',
}

export default function ProgressLog({ logs, phase, stats }: Props) {
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [logs.length])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      <div style={{ padding: '12px 16px', borderBottom: '1px solid #2d3148' }}>
        <h3 style={{ color: '#e2e8f0', fontSize: 14, margin: 0 }}>
          {phase === 'analyzing' ? 'Analyzing...' :
           phase === 'generating' ? 'Generating...' :
           phase === 'done' ? 'Complete' : 'Progress'}
        </h3>
      </div>

      {stats && (
        <div style={{ padding: '8px 16px', borderBottom: '1px solid #1e2030', display: 'flex', gap: 16, flexWrap: 'wrap' }}>
          {Object.entries(stats).map(([k, v]) => (
            <div key={k} style={{ fontSize: 11 }}>
              <span style={{ color: '#4b5563' }}>{k}: </span>
              <span style={{ color: '#94a3b8' }}>{String(v)}</span>
            </div>
          ))}
        </div>
      )}

      <div style={{ flex: 1, overflowY: 'auto', padding: '8px 16px', fontFamily: 'monospace', fontSize: 12 }}>
        {logs.map((log, i) => (
          <div key={i} style={{ color: LEVEL_COLORS[log.level] || '#94a3b8', marginBottom: 3, lineHeight: 1.4 }}>
            {log.message}
          </div>
        ))}
        <div ref={endRef} />
      </div>
    </div>
  )
}
