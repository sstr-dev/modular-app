import {
  Activity,
  History,
  Info,
  NotebookPen,
  Spool,
  Video,
  Wrench,
} from "lucide-react"
import { MaintenanceTasks } from "@/components/Maintenance/MaintenanceTasks"
import { CameraTab } from "@/components/Printers/Camera/PrinterCamera"
import { HistoryTab } from "@/components/Printers/Details/HistoryTab"
import { PrinterLog } from "@/components/Printers/Details/LogTab"
import { MaterialTab } from "@/components/Printers/Details/MaterialTab"
import { StatusTab } from "@/components/Printers/Details/StatusTab"
import {
  type Printer,
  PrinterFields,
} from "@/components/Printers/Details/shared"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"

/** Printer detail page: one tab per area (files in `Details/`). */
export function PrinterDetails({
  printer,
  userId,
  initialTab = "status",
}: {
  printer: Printer
  userId: string
  /** Tab shown first, e.g. "maintenance" from a link. */
  initialTab?: string
}) {
  const { user } = useAuth()
  // Superusers see the tab to add a camera.
  const showCameras = printer.cameras.length > 0 || user?.is_superuser === true
  return (
    <Tabs key={printer.id} defaultValue={initialTab} className="gap-4">
      <TabsList
        className="h-auto w-full justify-start gap-2 overflow-x-auto rounded-none border-b bg-transparent p-0 pb-2 [&>button]:flex-none"
        aria-label="Printer details"
      >
        <TabsTrigger value="status">
          <Activity aria-hidden="true" className="size-4" /> Status
        </TabsTrigger>
        <TabsTrigger value="material">
          <Spool aria-hidden="true" className="size-4" /> Material
        </TabsTrigger>
        {showCameras && (
          <TabsTrigger value="camera">
            <Video aria-hidden="true" className="size-4" /> Camera
            {printer.cameras.length > 1 && ` (${printer.cameras.length})`}
          </TabsTrigger>
        )}
        <TabsTrigger value="history">
          <History aria-hidden="true" className="size-4" /> Job history
        </TabsTrigger>
        <TabsTrigger value="maintenance">
          <Wrench aria-hidden="true" className="size-4" /> Maintenance
        </TabsTrigger>
        <TabsTrigger value="log">
          <NotebookPen aria-hidden="true" className="size-4" /> Log
        </TabsTrigger>
        <TabsTrigger value="info">
          <Info aria-hidden="true" className="size-4" /> Printer info
        </TabsTrigger>
      </TabsList>
      <TabsContent value="status">
        <StatusTab printer={printer} />
      </TabsContent>
      <TabsContent value="material">
        <MaterialTab printer={printer} />
      </TabsContent>
      {showCameras && (
        <TabsContent value="camera">
          <CameraTab printer={printer} />
        </TabsContent>
      )}
      <TabsContent value="history">
        <HistoryTab printer={printer} userId={userId} />
      </TabsContent>
      <TabsContent value="maintenance">
        <MaintenanceTasks
          subject={{ kind: "printer", id: printer.id, isHeld: printer.is_held }}
        />
      </TabsContent>
      <TabsContent value="log">
        <PrinterLog printerId={printer.id} />
      </TabsContent>
      <TabsContent value="info">
        <PrinterFields
          values={{
            Model: printer.model || printer.detected_model,
            Group: printer.group,
            "Detected model": printer.detected_model,
            "Detected name": printer.detected_name,
            Firmware: printer.detected_version,
          }}
        />
      </TabsContent>
    </Tabs>
  )
}
