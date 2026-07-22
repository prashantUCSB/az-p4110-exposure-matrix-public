'use client'

import dynamic from 'next/dynamic'
import type { PlotlyFigure } from '@/lib/types'

// SSR must be false — Plotly.js uses browser APIs
const Plot = dynamic(() => import('react-plotly.js'), { ssr: false })

interface Props {
  figure:    PlotlyFigure
  className?: string
}

export default function PlotlyChart({ figure, className }: Props) {
  return (
    <Plot
      data={figure.data as Plotly.Data[]}
      layout={{
        autosize:      true,
        paper_bgcolor: '#111827',
        plot_bgcolor:  '#111827',
        font:          { color: '#f9fafb', size: 12 },
        margin:        { t: 40, r: 20, b: 50, l: 60 },
        ...figure.layout,
      } as Partial<Plotly.Layout>}
      config={{ responsive: true, displaylogo: false }}
      className={className ?? 'w-full h-full min-h-[320px]'}
      useResizeHandler
    />
  )
}
