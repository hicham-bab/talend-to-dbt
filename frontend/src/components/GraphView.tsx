import React, { useCallback, useMemo } from 'react'
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  Node,
  Edge,
  useNodesState,
  useEdgesState,
  Position,
} from 'reactflow'
import type { NodeData } from '../App'

interface Props {
  nodes: NodeData[]
  edges: { id: string; source: string; target: string; animated: boolean }[]
  onNodeClick: (node: NodeData) => void
}

const LAYER_COLORS: Record<string, string> = {
  source: '#ef4444',
  staging: '#f59e0b',
  intermediate: '#3b82f6',
  mart: '#22c55e',
}

const LAYER_ORDER: Record<string, number> = {
  source: 0,
  staging: 1,
  intermediate: 2,
  mart: 3,
}

function layoutNodes(rawNodes: NodeData[]): Node[] {
  // Simple layered layout
  const byLayer: Record<string, NodeData[]> = {}
  for (const n of rawNodes) {
    const layer = n.data.layer || 'intermediate'
    if (!byLayer[layer]) byLayer[layer] = []
    byLayer[layer].push(n)
  }

  const result: Node[] = []
  const layers = Object.keys(byLayer).sort((a, b) => (LAYER_ORDER[a] ?? 2) - (LAYER_ORDER[b] ?? 2))

  for (let col = 0; col < layers.length; col++) {
    const layer = layers[col]
    const nodes = byLayer[layer]
    for (let row = 0; row < nodes.length; row++) {
      const n = nodes[row]
      const color = LAYER_COLORS[layer] || '#64748b'
      result.push({
        id: n.id,
        data: {
          ...n.data,
          label: (
            <div style={{ textAlign: 'center' }}>
              <div style={{ fontSize: 11, color: color, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.5px', marginBottom: 2 }}>
                {layer}
              </div>
              <div style={{ fontSize: 13, color: '#e2e8f0', fontWeight: 500 }}>
                {n.data.label}
              </div>
              <div style={{ fontSize: 10, color: '#64748b', marginTop: 2 }}>
                {n.data.component_type}
              </div>
            </div>
          ),
        },
        position: { x: col * 280 + 40, y: row * 120 + 40 },
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        style: {
          background: '#1a1d27',
          border: `1px solid ${color}40`,
          borderRadius: 8,
          padding: '8px 12px',
          minWidth: 180,
        },
      })
    }
  }

  return result
}

export default function GraphView({ nodes: rawNodes, edges: rawEdges, onNodeClick }: Props) {
  const initialNodes = useMemo(() => layoutNodes(rawNodes), [rawNodes])
  const initialEdges: Edge[] = useMemo(() =>
    rawEdges.map(e => ({
      ...e,
      style: { stroke: '#4b5563', strokeWidth: 1.5 },
      animated: true,
    })),
    [rawEdges]
  )

  const [nodes, , onNodesChange] = useNodesState(initialNodes)
  const [edges, , onEdgesChange] = useEdgesState(initialEdges)

  const handleNodeClick = useCallback((_: any, node: Node) => {
    const original = rawNodes.find(n => n.id === node.id)
    if (original) onNodeClick(original)
  }, [rawNodes, onNodeClick])

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onNodeClick={handleNodeClick}
      fitView
      fitViewOptions={{ padding: 0.2 }}
      style={{ background: '#0f1117' }}
    >
      <Background color="#1e2030" gap={20} />
      <Controls style={{ background: '#1a1d27', borderColor: '#2d3148' }} />
      <MiniMap
        nodeColor={(n) => LAYER_COLORS[n.data?.layer] || '#4b5563'}
        maskColor="#0f111780"
        style={{ background: '#13151f', borderColor: '#2d3148' }}
      />
    </ReactFlow>
  )
}
