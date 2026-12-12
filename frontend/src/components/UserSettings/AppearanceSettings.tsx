import { Check } from "lucide-react"
import type { ReactNode } from "react"

import { MODE_ICONS } from "@/components/Common/Appearance"
import { useAppearance } from "@/hooks/useAppearance"
import { ACCENTS, type Appearance, BASES, MODES, RADII } from "@/lib/appearance"
import { cn } from "@/lib/utils"

type Choice<K extends keyof Appearance> = {
  field: K
  title: string
  description: string
  options: readonly { value: Appearance[K]; label: string }[]
  preview: (value: Appearance[K]) => ReactNode
}

function ChoiceGroup<K extends keyof Appearance>({
  field,
  title,
  description,
  options,
  preview,
}: Choice<K>) {
  const { appearance, change } = useAppearance()
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{title}</legend>
      <p className="text-sm text-muted-foreground">{description}</p>
      <div className="flex flex-wrap gap-2">
        {options.map(({ value, label }) => {
          const selected = appearance[field] === value
          return (
            <button
              key={value}
              type="button"
              aria-pressed={selected}
              data-testid={`appearance-${field}-${value}`}
              onClick={() => change({ [field]: value })}
              className={cn(
                "flex min-w-24 flex-col items-center gap-2 rounded-md border p-3 text-sm transition-colors hover:bg-accent",
                selected && "border-primary ring-2 ring-primary/30",
              )}
            >
              {preview(value)}
              <span className="flex items-center gap-1">
                {selected && <Check className="size-3.5" aria-hidden />}
                {label}
              </span>
            </button>
          )
        })}
      </div>
    </fieldset>
  )
}

const AppearanceSettings = () => (
  <div className="max-w-3xl space-y-6">
    <div>
      <h3 className="py-4 text-lg font-semibold">Appearance</h3>
      <p className="text-sm text-muted-foreground">
        Changes apply at once and are saved to your account, so every device you
        sign in on uses them.
      </p>
    </div>
    <ChoiceGroup
      field="mode"
      title="Mode"
      description="System follows the light or dark setting of the device."
      options={MODES}
      preview={(value) => {
        const Icon = MODE_ICONS[value]
        return <Icon className="size-5 text-muted-foreground" aria-hidden />
      }}
    />
    <ChoiceGroup
      field="accent"
      title="Accent color"
      description="Buttons, links and highlights."
      options={ACCENTS}
      preview={(value) => (
        <span
          data-accent={value}
          aria-hidden
          className="size-6 rounded-full bg-primary"
        />
      )}
    />
    <ChoiceGroup
      field="base"
      title="Base tint"
      description="Backgrounds, borders and secondary text."
      options={BASES}
      preview={(value) => (
        <span
          data-base={value}
          aria-hidden
          className="flex h-10 w-16 flex-col gap-1 rounded-sm border bg-card p-1.5"
        >
          <span className="h-1.5 w-full rounded-full bg-foreground/80" />
          <span className="h-1.5 w-2/3 rounded-full bg-muted-foreground/60" />
          <span className="mt-auto h-1.5 w-full rounded-full bg-muted" />
        </span>
      )}
    />
    <ChoiceGroup
      field="radius"
      title="Corners"
      description="Rounding of buttons, fields, cards and dialogs."
      options={RADII}
      preview={(value) => (
        <span
          data-radius={value}
          aria-hidden
          className="h-8 w-12 rounded-lg border-2 border-muted-foreground/50"
        />
      )}
    />
  </div>
)

export default AppearanceSettings
