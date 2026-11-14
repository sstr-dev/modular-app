import { useMutation } from "@tanstack/react-query"
import { Gauge, House, Thermometer } from "lucide-react"
import { useState } from "react"
import { PrintersService } from "@/client"
import type { Printer } from "@/components/Printers/Details/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

/** Providers whose agent implements home, temperature and speed. */
export const MOTION_PROVIDERS = new Set(["moonraker", "octoprint"])

type Heater = "nozzle" | "bed"

/** Home, heater targets and speed factor (printers:operate). */
export function PrinterControlsDialog({
  printer,
  open,
  onOpenChange,
  onDone,
}: {
  printer: Printer
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: () => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const printing = ["printing", "paused"].includes(printer.state)
  const tools = printer.tool_count ?? 1
  const [tool, setTool] = useState(0)
  const [nozzle, setNozzle] = useState("")
  const [bed, setBed] = useState("")
  const [speed, setSpeed] = useState("100")
  const done = (message: string) => {
    showSuccessToast(message)
    onDone()
  }
  const home = useMutation({
    mutationFn: () =>
      PrintersService.home({ path: { printer_id: printer.id } }),
    onSuccess: () => done("Homing sent"),
    onError: handleError.bind(showErrorToast),
  })
  const temperature = useMutation({
    mutationFn: ({ heater, target }: { heater: Heater; target: number }) =>
      PrintersService.setTemperature({
        path: { printer_id: printer.id },
        body: { heater, tool: heater === "bed" ? 0 : tool, target },
      }),
    onSuccess: (_, { heater, target }) =>
      done(
        `${heater === "bed" ? "Bed" : `Nozzle T${tool}`} ${target ? `target ${target} °C` : "off"}`,
      ),
    onError: handleError.bind(showErrorToast),
  })
  const speedFactor = useMutation({
    mutationFn: (percent: number) =>
      PrintersService.setSpeed({
        path: { printer_id: printer.id },
        body: { percent },
      }),
    onSuccess: (_, percent) => done(`Speed ${percent} %`),
    onError: handleError.bind(showErrorToast),
  })
  const busy = home.isPending || temperature.isPending || speedFactor.isPending
  const heaterRow = (
    heater: Heater,
    value: string,
    setValue: (value: string) => void,
    max: number,
  ) => (
    <form
      className="flex items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        if (value.trim()) temperature.mutate({ heater, target: Number(value) })
      }}
    >
      <div className="flex-1 space-y-2">
        <Label htmlFor={`target-${heater}`}>
          {heater === "bed" ? "Bed target (°C)" : "Nozzle target (°C)"}
        </Label>
        <Input
          id={`target-${heater}`}
          type="number"
          min={0}
          max={max}
          step={1}
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
      </div>
      <LoadingButton
        type="submit"
        variant="outline"
        disabled={busy || !value.trim()}
        loading={
          temperature.isPending && temperature.variables?.heater === heater
        }
      >
        <Thermometer /> Set
      </LoadingButton>
      <Button
        type="button"
        variant="outline"
        disabled={busy}
        onClick={() => temperature.mutate({ heater, target: 0 })}
      >
        Off
      </Button>
    </form>
  )
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Controls: {printer.name}</DialogTitle>
          <DialogDescription>
            Commands go through the printer&apos;s agent and need the matching
            allowed actions (home, temperature, speed).
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-5">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm text-muted-foreground">
              {printing
                ? "Homing is not possible while printing."
                : "Move all axes to their home position."}
            </p>
            <LoadingButton
              variant="outline"
              disabled={busy || printing}
              loading={home.isPending}
              onClick={() => home.mutate()}
            >
              <House /> Home
            </LoadingButton>
          </div>
          {tools > 1 && (
            <div className="space-y-2">
              <Label htmlFor="controls-tool">Tool</Label>
              <NativeSelect
                id="controls-tool"
                value={tool}
                onChange={(event) => setTool(Number(event.target.value))}
              >
                {Array.from({ length: tools }, (_, index) => (
                  <option key={index} value={index}>
                    T{index}
                  </option>
                ))}
              </NativeSelect>
            </div>
          )}
          {heaterRow("nozzle", nozzle, setNozzle, 350)}
          {heaterRow("bed", bed, setBed, 150)}
          <form
            className="flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              speedFactor.mutate(Number(speed))
            }}
          >
            <div className="flex-1 space-y-2">
              <Label htmlFor="controls-speed">Speed (%)</Label>
              <Input
                id="controls-speed"
                type="number"
                min={10}
                max={300}
                step={5}
                value={speed}
                onChange={(event) => setSpeed(event.target.value)}
              />
            </div>
            <LoadingButton
              type="submit"
              variant="outline"
              disabled={busy || !speed.trim()}
              loading={speedFactor.isPending}
            >
              <Gauge /> Set
            </LoadingButton>
          </form>
        </div>
      </DialogContent>
    </Dialog>
  )
}
