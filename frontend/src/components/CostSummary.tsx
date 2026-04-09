import React, { useEffect, useState } from 'react'

interface Props {
  platform: string
}

interface CostData {
  current_annual: number
  proposed_annual: number
  annual_savings: number
  savings_percentage: number
  payback_months: number
  migration_hours: number
  migration_days: number
}

export default function CostSummary({ platform }: Props) {
  const [data, setData] = useState<CostData | null>(null)

  useEffect(() => {
    fetch(`/api/cost?platform=${platform}`)
      .then(r => r.json())
      .then(setData)
      .catch(() => {})
  }, [platform])

  if (!data) return <div style={{ padding: 16, color: '#4b5563' }}>Loading cost data...</div>

  const fmt = (n: number) => n.toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })

  return (
    <div style={{ padding: 16, overflowY: 'auto', flex: 1 }}>
      <h3 style={{ color: '#e2e8f0', fontSize: 15, margin: '0 0 16px 0' }}>Cost Comparison</h3>

      <div style={{ display: 'grid', gap: 12 }}>
        <CostCard label="Current (Talend)" value={fmt(data.current_annual)} sublabel="/year" color="#ef4444" />
        <CostCard label="Proposed (dbt)" value={fmt(data.proposed_annual)} sublabel="/year" color="#22c55e" />

        <div style={{ background: '#1a1d27', borderRadius: 8, padding: 16, border: '1px solid #22c55e30' }}>
          <div style={{ color: '#64748b', fontSize: 12, marginBottom: 4 }}>Annual Savings</div>
          <div style={{ color: '#22c55e', fontSize: 24, fontWeight: 700 }}>
            {fmt(data.annual_savings)}
          </div>
          <div style={{ color: '#22c55e', fontSize: 13 }}>
            {data.savings_percentage.toFixed(0)}% reduction
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
          <div style={{ background: '#1a1d27', borderRadius: 8, padding: 12 }}>
            <div style={{ color: '#64748b', fontSize: 11 }}>Migration Effort</div>
            <div style={{ color: '#e2e8f0', fontSize: 16, fontWeight: 600 }}>{data.migration_days.toFixed(0)} days</div>
            <div style={{ color: '#4b5563', fontSize: 11 }}>{data.migration_hours.toFixed(0)} hours</div>
          </div>
          <div style={{ background: '#1a1d27', borderRadius: 8, padding: 12 }}>
            <div style={{ color: '#64748b', fontSize: 11 }}>Payback Period</div>
            <div style={{ color: '#e2e8f0', fontSize: 16, fontWeight: 600 }}>{data.payback_months.toFixed(1)} mo</div>
          </div>
        </div>
      </div>
    </div>
  )
}

function CostCard({ label, value, sublabel, color }: { label: string; value: string; sublabel: string; color: string }) {
  return (
    <div style={{ background: '#1a1d27', borderRadius: 8, padding: 12, borderLeft: `3px solid ${color}` }}>
      <div style={{ color: '#64748b', fontSize: 12 }}>{label}</div>
      <div style={{ color: '#e2e8f0', fontSize: 18, fontWeight: 600 }}>
        {value} <span style={{ color: '#4b5563', fontSize: 12, fontWeight: 400 }}>{sublabel}</span>
      </div>
    </div>
  )
}
