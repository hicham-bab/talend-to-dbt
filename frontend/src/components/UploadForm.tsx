import React, { useRef, useState } from 'react'

interface Props {
  onSubmit: (file: File, platform: string) => void
}

const PLATFORMS = [
  { value: 'databricks', label: 'Databricks' },
  { value: 'snowflake', label: 'Snowflake' },
  { value: 'bigquery', label: 'BigQuery' },
  { value: 'redshift', label: 'Redshift' },
  { value: 'postgres', label: 'PostgreSQL' },
]

export default function UploadForm({ onSubmit }: Props) {
  const [platform, setPlatform] = useState('databricks')
  const [dragOver, setDragOver] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  function handleDrop(e: React.DragEvent) {
    e.preventDefault()
    setDragOver(false)
    const f = e.dataTransfer.files[0]
    if (f) setFile(f)
  }

  function handleSubmit() {
    if (file) onSubmit(file, platform)
  }

  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', padding: 40 }}>
      <div style={{ maxWidth: 500, width: '100%' }}>
        <h2 style={{ color: '#e2e8f0', fontSize: 24, marginBottom: 8, fontWeight: 600 }}>
          Migrate Talend to dbt
        </h2>
        <p style={{ color: '#64748b', fontSize: 14, marginBottom: 32 }}>
          Upload a Talend project export (.zip) to analyze and convert to a dbt project.
        </p>

        <div
          onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
          onDragLeave={() => setDragOver(false)}
          onDrop={handleDrop}
          onClick={() => inputRef.current?.click()}
          style={{
            border: `2px dashed ${dragOver ? '#7c6ef5' : '#2d3148'}`,
            borderRadius: 12,
            padding: 40,
            textAlign: 'center',
            cursor: 'pointer',
            background: dragOver ? '#1a1d27' : '#13151f',
            marginBottom: 24,
            transition: 'all 0.2s',
          }}
        >
          <input
            ref={inputRef}
            type="file"
            accept=".zip,.item"
            style={{ display: 'none' }}
            onChange={(e) => { if (e.target.files?.[0]) setFile(e.target.files[0]) }}
          />
          {file ? (
            <div>
              <div style={{ color: '#22c55e', fontSize: 16, marginBottom: 4 }}>{file.name}</div>
              <div style={{ color: '#64748b', fontSize: 13 }}>{(file.size / 1024).toFixed(1)} KB</div>
            </div>
          ) : (
            <div>
              <div style={{ color: '#94a3b8', fontSize: 14, marginBottom: 4 }}>
                Drop Talend export here or click to browse
              </div>
              <div style={{ color: '#4b5563', fontSize: 12 }}>.zip or .item files</div>
            </div>
          )}
        </div>

        <div style={{ marginBottom: 24 }}>
          <label style={{ color: '#94a3b8', fontSize: 13, display: 'block', marginBottom: 8 }}>
            Target Platform
          </label>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {PLATFORMS.map(p => (
              <button
                key={p.value}
                onClick={() => setPlatform(p.value)}
                style={{
                  padding: '8px 16px',
                  borderRadius: 6,
                  border: platform === p.value ? '1px solid #7c6ef5' : '1px solid #2d3148',
                  background: platform === p.value ? '#1e1b4b' : '#1a1d27',
                  color: platform === p.value ? '#a78bfa' : '#94a3b8',
                  cursor: 'pointer',
                  fontSize: 13,
                }}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        <button
          onClick={handleSubmit}
          disabled={!file}
          style={{
            width: '100%',
            padding: '12px 24px',
            borderRadius: 8,
            border: 'none',
            background: file ? '#7c6ef5' : '#2d3148',
            color: file ? '#fff' : '#4b5563',
            cursor: file ? 'pointer' : 'not-allowed',
            fontSize: 15,
            fontWeight: 600,
          }}
        >
          Analyze Talend Project
        </button>
      </div>
    </div>
  )
}
