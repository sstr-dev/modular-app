import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { History, Nfc, Settings2 } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"
import { NfcService, type ReaderActionPublic, type TagScan } from "@/client"
import {
  nfcReadReaderActionsOptions,
  nfcReadReaderActionsQueryKey,
  nfcReadScanStationsOptions,
  nfcReadScansOptions,
  printersListPrintersOptions,
} from "@/client/@tanstack/react-query.gen"
import { EmptyState } from "@/components/Common/EmptyState"
import { ErrorNotice } from "@/components/Common/Notice"
import { useFilamentProfiles } from "@/components/Printers/Filament/Filament"
import { useNfcReaders } from "@/components/Printers/Nfc/FilamentTags"
import { scansHeld } from "@/components/Printers/Nfc/scanHolds"
import { TagOwnerPanel } from "@/components/Printers/Nfc/TagAssignment"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { getRpcClient } from "@/lib/rpc"
import { formatTimestamp, handleError } from "@/utils"

// Fallback while the live connection is down.
const POLL_MS = 5000

/** A scan on an NFC reader: owner, the reader's action and next steps. */
function ScanDialog({ scan, onClose }: { scan: TagScan; onClose: () => void }) {
  const profiles = useFilamentProfiles()
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Nfc /> Tag scanned
          </DialogTitle>
          <DialogDescription>
            {scan.reader_name ?? "NFC reader"} · {formatTimestamp(scan.at)} ·
            UID <span className="font-mono">{scan.uid}</span>
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {scan.action && <Badge variant="success">{scan.action}</Badge>}
          {scan.error && <ErrorNotice>{scan.error}</ErrorNotice>}
          {scan.owner && (
            <TagOwnerPanel
              owner={scan.owner}
              profiles={profiles.data?.profiles ?? []}
            />
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Paired devices that report scans (spool stations), with online state. */
function useScanStations() {
  const { can } = useAuth()
  return useQuery({
    ...nfcReadScanStationsOptions(),
    enabled: can("printers:read"),
    staleTime: 30_000,
    // A station coming online should start the watcher without a reload.
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  })
}

/**
 * App-wide: while an NFC reader or a spool station is online, new scans arrive
 * over the live connection (JSON-RPC `nfc.scans.subscribe`) and open a dialog;
 * without the connection the app polls every few seconds. Scans from before
 * the page was opened, and scans during an explicit read/write, are not shown
 * (see the recent scans list instead).
 */
export function TagScanWatcher() {
  const { user, can } = useAuth()
  const readers = useNfcReaders()
  const stations = useScanStations()
  const active =
    can("printers:read") &&
    (!!readers.data?.some((reader) => reader.online) ||
      !!stations.data?.some((station) => station.online))
  const [connected, setConnected] = useState(false)
  const [shown, setShown] = useState<TagScan | null>(null)
  // Time of the newest scan already handled; undefined until primed.
  const cursor = useRef<string | null | undefined>(undefined)
  const handle = useCallback((scans: TagScan[]) => {
    const newest = scans[0]
    if (cursor.current === undefined) {
      cursor.current = newest?.at ?? null
      return
    }
    if (!newest || (cursor.current && newest.at <= cursor.current)) return
    cursor.current = newest.at
    if (!scansHeld()) setShown(newest)
  }, [])
  useEffect(() => {
    setConnected(false)
    if (!active || !user?.id) return
    return getRpcClient(user.id).subscribe(
      "nfc.scans.subscribe",
      {},
      (value) => {
        const frame = value as {
          type: string
          latest?: string | null
          scans?: TagScan[]
        }
        if (frame.type === "ready") {
          if (cursor.current === undefined)
            cursor.current = frame.latest ?? null
        } else if (frame.type === "scans" && frame.scans) handle(frame.scans)
      },
      setConnected,
    )
  }, [active, user?.id, handle])
  const polled = useQuery({
    queryKey: ["nfc-scans-fallback"],
    queryFn: async () =>
      (
        await NfcService.readScans({
          query: { after: cursor.current ?? null },
        })
      ).data,
    enabled: active && !connected,
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
  })
  useEffect(() => {
    if (polled.data) handle(polled.data)
  }, [polled.data, handle])
  if (!shown) return null
  return <ScanDialog scan={shown} onClose={() => setShown(null)} />
}

function ReaderActionRow({
  instanceId,
  name,
  current,
}: {
  instanceId: string
  name: string
  current: ReaderActionPublic | undefined
}) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const printers = useQuery(
    printersListPrintersOptions({ query: { limit: 100 } }),
  )
  const [printerId, setPrinterId] = useState(current?.printer_id ?? "")
  const [tool, setTool] = useState(current?.tool ?? 0)
  const printer = printers.data?.data.find((item) => item.id === printerId)
  const save = useMutation({
    mutationFn: async () =>
      NfcService.updateReaderAction({
        path: { instance_id: instanceId },
        body: { printer_id: printerId || null, tool: printerId ? tool : 0 },
      }),
    onSuccess: () => {
      showSuccessToast(`Scan action of ${name} saved`)
      void cache.invalidateQueries({
        queryKey: nfcReadReaderActionsQueryKey(),
      })
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <li className="flex flex-wrap items-end gap-2 py-2">
      <div className="w-full font-medium sm:w-40">{name}</div>
      <NativeSelect
        aria-label={`Printer of ${name}`}
        value={printerId}
        onChange={(event) => {
          setPrinterId(event.target.value)
          setTool(0)
        }}
        className="w-52"
      >
        <option value="">Only show scans</option>
        {(printers.data?.data ?? []).map((item) => (
          <option key={item.id} value={item.id}>
            Assign to {item.name}
          </option>
        ))}
      </NativeSelect>
      {printer && printer.tool_count > 1 && (
        <NativeSelect
          aria-label={`Tool of ${name}`}
          value={tool}
          onChange={(event) => setTool(Number(event.target.value))}
          className="w-24"
        >
          {Array.from({ length: printer.tool_count }, (_, index) => (
            <option key={index} value={index}>
              T{index}
            </option>
          ))}
        </NativeSelect>
      )}
      <LoadingButton
        size="sm"
        loading={save.isPending}
        onClick={() => save.mutate()}
      >
        Save
      </LoadingButton>
    </li>
  )
}

/** Scan actions per NFC reader (printers:operate). */
export function ReaderActionsButton() {
  const { can } = useAuth()
  const readers = useNfcReaders()
  const [open, setOpen] = useState(false)
  const actions = useQuery({
    ...nfcReadReaderActionsOptions(),
    enabled: open,
  })
  // Stations only show scans; scan actions are for agent readers.
  const agentReaders = (readers.data ?? []).filter(
    (reader) => reader.kind === "agent",
  )
  if (!can("printers:operate") || !agentReaders.length) return null
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Settings2 /> Scan actions
      </Button>
      {open && (
        <Dialog open onOpenChange={setOpen}>
          <DialogContent className="sm:max-w-2xl">
            <DialogHeader>
              <DialogTitle>Scan actions</DialogTitle>
              <DialogDescription>
                A tag placed on a reader always opens its spool or profile in
                the app. With a printer, the tag's spool (or profile) is also
                assigned to that printer's tool, e.g. for a reader mounted at
                the printer.
              </DialogDescription>
            </DialogHeader>
            {actions.data && (
              <ul className="divide-y">
                {agentReaders.map((reader) => (
                  <ReaderActionRow
                    key={reader.instance_id}
                    instanceId={reader.instance_id}
                    name={`${reader.name} (${reader.agent_name})`}
                    current={actions.data.find(
                      (item) => item.instance_id === reader.instance_id,
                    )}
                  />
                ))}
              </ul>
            )}
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}

function ownerSummary(
  scan: TagScan,
  profileName: (id: string) => string | undefined,
) {
  const owner = scan.owner
  if (scan.error || owner?.error) return scan.error ?? owner?.error ?? ""
  if (owner?.spool) return `Spool: ${owner.spool.title}`
  if (owner?.profile_id)
    return `Profile: ${profileName(owner.profile_id) ?? "unknown profile"}`
  return "Not assigned"
}

/** The last scans of readers and stations (one day, newest first). */
export function RecentScansButton() {
  const { can } = useAuth()
  const readers = useNfcReaders()
  const stations = useScanStations()
  const profiles = useFilamentProfiles()
  const [open, setOpen] = useState(false)
  const [shown, setShown] = useState<TagScan | null>(null)
  const scans = useQuery({
    ...nfcReadScansOptions(),
    enabled: open,
    refetchInterval: open ? POLL_MS : false,
  })
  if (
    !can("printers:read") ||
    (!readers.data?.length && !stations.data?.length)
  )
    return null
  const profileName = (id: string) =>
    profiles.data?.profiles.find((profile) => profile.id === id)?.name
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <History /> Recent scans
      </Button>
      {open && !shown && (
        <Dialog open onOpenChange={setOpen}>
          <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
            <DialogHeader>
              <DialogTitle>Recent scans</DialogTitle>
              <DialogDescription>
                Tags placed on NFC readers and spool stations in the last 24
                hours, newest first. Open a scan to assign or weigh its spool.
              </DialogDescription>
            </DialogHeader>
            {scans.isError && (
              <ErrorNotice>Unable to load the scans.</ErrorNotice>
            )}
            {scans.data && scans.data.length === 0 && (
              <EmptyState
                compact
                icon={Nfc}
                title="No scans yet"
                description="Scans are kept for one day (needs Redis)."
              />
            )}
            {scans.data && scans.data.length > 0 && (
              <ul className="divide-y">
                {scans.data.map((scan) => (
                  <li
                    key={scan.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2"
                  >
                    <div className="min-w-0 text-sm">
                      <p className="font-medium">
                        {ownerSummary(scan, profileName)}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {scan.reader_name ?? "NFC reader"} ·{" "}
                        {formatTimestamp(scan.at)} ·{" "}
                        <span className="font-mono">{scan.uid}</span>
                      </p>
                      {scan.action && (
                        <Badge variant="success" className="mt-1">
                          {scan.action}
                        </Badge>
                      )}
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setShown(scan)}
                    >
                      Open
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </DialogContent>
        </Dialog>
      )}
      {shown && <ScanDialog scan={shown} onClose={() => setShown(null)} />}
    </>
  )
}
