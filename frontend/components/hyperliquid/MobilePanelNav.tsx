import { Button } from '../ui/button'

type MobilePanelNavProps<Id extends string> = {
  panels: ReadonlyArray<{ id: Id; label: string }>
  current: Id
  onChange: (id: Id) => void
  className?: string
}

export function MobilePanelNav<Id extends string>({
  panels,
  current,
  onChange,
  className,
}: MobilePanelNavProps<Id>) {
  return (
    <div className={`flex gap-2 overflow-x-auto ${className ?? ''}`}>
      {panels.map((panel) => (
        <Button
          key={panel.id}
          variant={current === panel.id ? 'default' : 'secondary'}
          size="sm"
          onClick={() => onChange(panel.id)}
        >
          {panel.label}
        </Button>
      ))}
    </div>
  )
}
