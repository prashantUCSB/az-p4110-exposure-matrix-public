import type { SimParams, SimCell } from '@/lib/types'

interface Props {
  params: SimParams
  cells:  SimCell[]
}

export default function QuizPanel(_props: Props) {
  return (
    <div className="flex flex-col gap-2 p-4 max-w-lg">
      <h2 className="text-base font-semibold text-gray-100">Quiz</h2>
      <p className="text-sm text-gray-400">Under development.</p>
    </div>
  )
}
