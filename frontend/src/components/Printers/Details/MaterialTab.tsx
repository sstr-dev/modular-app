import {
  type Printer,
  PrinterFields,
} from "@/components/Printers/Details/shared"
import {
  colorHex,
  LoadedFilamentEditor,
  MaterialUnits,
  printerTool,
  Swatch,
  useFilamentLibrary,
} from "@/components/Printers/Filament/Filament"
import {
  ToolSpool,
  useInventoryStatus,
} from "@/components/Printers/Inventory/SpoolInventory"
import { Badge } from "@/components/ui/badge"
import useAuth from "@/hooks/useAuth"

/** Loaded filament and spool per tool, material slots reported by the printer. */
export function MaterialTab({ printer }: { printer: Printer }) {
  return (
    <div className="space-y-6">
      <PrinterTools printer={printer} />
      <PrinterFields
        values={{
          "Active tool": printer.active_tool,
          "Selected material slot": printer.active_material_slot,
          "Last reported material slot": printer.last_material_slot,
          "Filament used (job total)":
            printer.filament_used_mm == null
              ? null
              : `${(printer.filament_used_mm / 1000).toFixed(2)} m`,
        }}
      />
      <MaterialUnits printer={printer} />
    </div>
  )
}

/** Tool index from a reported active tool ("extruder" = 0, "extruder2" = 2). */
const activeToolIndex = (name: string | null | undefined) => {
  const match = /^extruder(\d*)$/.exec(name ?? "")
  return match ? Number(match[1] || 0) : null
}

/** Loaded filament and inventory spool per tool (one card per tool on multi-tool printers). */
function PrinterTools({ printer }: { printer: Printer }) {
  const { can } = useAuth()
  const library = useFilamentLibrary()
  const inventory = useInventoryStatus()
  const count = printer.tool_count ?? 1
  const multi = count > 1
  const active = activeToolIndex(printer.active_tool)
  const tools = Array.from({ length: count }, (_, index) =>
    printerTool(printer, index),
  )
  return (
    <section className="space-y-3" aria-label="Loaded filament">
      <h3 className="font-medium">
        {multi ? `Tools (${count})` : "Loaded filament"}
      </h3>
      <p className="text-sm text-muted-foreground">
        Recorded by operators from the filament library; not reported by the
        printer.
        {multi &&
          " Tool numbers match the slicer (T0 is the first tool). Usage per tool comes from the uploaded print file with the same name; tools remapped on the printer are not detected."}
        {inventory.data?.enabled &&
          ` Filament used by recorded prints is booked to each tool's ${inventory.data.label} spool.`}
        {printer.provider === "moonraker" &&
          inventory.data?.provider === "spoolman" &&
          " Leave the spool empty if Moonraker already reports usage to Spoolman itself."}
      </p>
      <div className={multi ? "grid gap-4 xl:grid-cols-2" : "space-y-4"}>
        {tools.map((tool) => (
          <div
            key={tool.index}
            className={multi ? "space-y-3 rounded-md border p-4" : "space-y-4"}
          >
            {multi && (
              <div className="flex items-center gap-2">
                <span className="font-mono font-medium">T{tool.index}</span>
                {active === tool.index && <Badge variant="info">Active</Badge>}
              </div>
            )}
            {can("printers:operate") ? (
              <LoadedFilamentEditor
                // Remount when the saved filament changes; prefixed so it never
                // equals the sibling spool key (both are "null:null" when unset).
                key={`filament:${tool.material}:${tool.color}`}
                printer={printer}
                tool={tool.index}
              />
            ) : (
              <p className="inline-flex items-center gap-1.5 text-sm">
                <Swatch
                  hex={colorHex(library.data, tool.material, tool.color)}
                />
                {[tool.material, tool.color].filter(Boolean).join(" · ") ||
                  "No filament recorded"}
              </p>
            )}
            <ToolSpool
              key={`spool:${tool.spool_provider}:${tool.spool_id}`}
              printer={printer}
              tool={tool.index}
            />
          </div>
        ))}
      </div>
    </section>
  )
}
