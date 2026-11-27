import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  Bot,
  Boxes,
  ClipboardCheck,
  Link2,
  Network,
  Printer,
  Radio,
  Trash2,
} from "lucide-react"
import { useState } from "react"
import {
  AssetsService,
  type ExternalLinkPublic,
  type LinkCandidate,
  type LinkTarget,
} from "@/client"
import {
  assetsLinkCandidatesOptions,
  assetsLinkTargetsOptions,
  assetsListLinksOptions,
  assetsLookupLinkOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { WarningNotice } from "@/components/Common/Notice"
import {
  type RowAction,
  RowActionsMenu,
} from "@/components/Common/RowActionsMenu"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import useAuth from "@/hooks/useAuth"
import { locationOptions, useAssetLookups, useAssetMutation } from "./common"
import { EditDialog } from "./EditDialog"
import {
  ExternalSourceLink,
  InventoryDialog,
  useInventorySources,
} from "./InventoryLinks"
import { SelectField, usePickerOptions } from "./Pickers"

type ObjectType = LinkCandidate["object_type"]

const objectLabels: Record<ObjectType, string> = {
  printer: "Printer",
  device: "Station",
  agent: "Agent",
}
const objectIcons = { printer: Printer, device: Radio, agent: Bot }

/** Agents become services, printers and stations assets. */
const isService = (type: ObjectType) => type === "agent"

const ago = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString() : null

/**
 * Record a printer, station or agent: create its asset (or service for an
 * agent) or link it to an existing one.
 */
export function RecordDialog({
  candidate,
  onClose,
}: {
  candidate: Pick<LinkCandidate, "object_type" | "external_id" | "name">
  onClose: () => void
}) {
  const service = isService(candidate.object_type)
  const { types, locations } = useAssetLookups()
  const options = usePickerOptions({ withServices: service })
  const [mode, setMode] = useState<"create" | "link">("create")
  const kinds = types.data?.data ?? []
  const guess =
    kinds.find((kind) =>
      candidate.object_type === "printer"
        ? /print/i.test(kind.name)
        : /station|iot/i.test(`${kind.name} ${kind.category}`),
    ) ?? kinds[0]
  const [typeId, setTypeId] = useState("")
  const [locationId, setLocationId] = useState("")
  const [targetId, setTargetId] = useState("")
  const chosenType = typeId || guess?.id || ""
  const save = useAssetMutation(
    () =>
      mode === "create"
        ? AssetsService.recordLink({
            body: {
              object_type: candidate.object_type,
              external_id: candidate.external_id,
              type_id: service ? null : chosenType || null,
              location_id: locationId || null,
            },
          })
        : AssetsService.createLink({
            body: {
              object_type: candidate.object_type,
              external_id: candidate.external_id,
              [service ? "service_id" : "asset_id"]: targetId,
            },
          }),
    mode === "create"
      ? `${service ? "Service" : "Asset"} created and linked`
      : "Linked",
    onClose,
  )
  const label = objectLabels[candidate.object_type].toLowerCase()
  return (
    <EditDialog
      title={`Record ${candidate.name}`}
      description={
        service
          ? "Agents are recorded as services; printers they run are related to them."
          : `The ${label} stays in its module; the asset adds purchase, location, warranty and documents. Name and state are read from the ${label}.`
      }
      pending={save.isPending}
      submitLabel={mode === "create" ? "Create and link" : "Link"}
      onSubmit={() => {
        if (mode === "link" ? targetId : service || chosenType)
          save.mutate(undefined)
      }}
      onClose={onClose}
    >
      <fieldset className="flex flex-wrap gap-4 text-sm">
        <legend className="sr-only">Mode</legend>
        {(["create", "link"] as const).map((value) => (
          <label key={value} className="flex items-center gap-2">
            <input
              type="radio"
              name="record-mode"
              checked={mode === value}
              onChange={() => setMode(value)}
            />
            {value === "create"
              ? `Create a new ${service ? "service" : "asset"}`
              : `Link an existing ${service ? "service" : "asset"}`}
          </label>
        ))}
      </fieldset>
      {mode === "create" && !service && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="record-type">Asset type</Label>
            <NativeSelect
              id="record-type"
              value={chosenType}
              onChange={(event) => setTypeId(event.target.value)}
            >
              {kinds.map((kind) => (
                <option key={kind.id} value={kind.id}>
                  {kind.name}
                </option>
              ))}
            </NativeSelect>
          </div>
          <SelectField
            id="record-location"
            label="Location"
            value={locationId}
            onChange={setLocationId}
            options={locationOptions(locations.data?.data ?? [])}
          />
        </div>
      )}
      {mode === "create" && !service && !kinds.length && (
        <WarningNotice title="No asset types">
          Create an asset type first (Assets → Types &amp; models).
        </WarningNotice>
      )}
      {mode === "link" && (
        <SelectField
          id="record-target"
          label={service ? "Service" : "Asset"}
          value={targetId}
          onChange={setTargetId}
          options={
            service
              ? options.services("Choose a service")
              : options.assets("Choose an asset")
          }
        />
      )}
    </EditDialog>
  )
}

/** Printers, stations and agents linked to an asset or service. */
export function LinkedObjects({
  assetId,
  serviceId,
}: {
  assetId?: string
  serviceId?: string
}) {
  const { can } = useAuth()
  const confirm = useConfirm()
  const [picking, setPicking] = useState(false)
  const [inventory, setInventory] = useState(false)
  const sources = useInventorySources()
  const links = useQuery(
    assetsListLinksOptions({
      query: { asset_id: assetId, service_id: serviceId },
    }),
  )
  const remove = useAssetMutation(
    (id: string) => AssetsService.deleteLink({ path: { link_id: id } }),
    "Link removed",
  )
  const fill = useAssetMutation(
    async (id: string) =>
      (await AssetsService.fillFromLink({ path: { link_id: id } })).data,
    (result) =>
      result?.filled.length
        ? `Filled in ${result.filled.join(", ")}`
        : "Nothing to fill in: the asset has these fields already",
  )
  const canWrite = can("assets:write")
  const items = links.data?.data ?? []
  return (
    <div className="space-y-2">
      {items.length ? (
        <ul className="divide-y rounded-md border text-sm">
          {items.map((item) => (
            <LinkRow
              key={item.id}
              item={item}
              actions={
                canWrite ? (
                  <RowActionsMenu
                    label={`Actions for ${item.name}`}
                    actions={[
                      {
                        label: "Fill in empty fields",
                        icon: <ClipboardCheck />,
                        hidden:
                          !assetId ||
                          item.system === "internal" ||
                          item.missing,
                        onSelect: () => fill.mutate(item.id),
                      },
                      {
                        label: "Unlink",
                        icon: <Trash2 />,
                        destructive: true,
                        onSelect: async () => {
                          if (
                            await confirm({
                              title: `Unlink ${item.name}?`,
                              description:
                                "Both records stay; only the link is removed.",
                              confirmLabel: "Unlink",
                              destructive: true,
                            })
                          )
                            remove.mutate(item.id)
                        },
                      },
                    ]}
                  />
                ) : null
              }
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">
          Not linked to a {serviceId ? "printer agent" : "printer or station"}
          {sources.length
            ? ` or ${sources.map((item) => item.label).join(", ")}`
            : ""}
          .
        </p>
      )}
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => setPicking(true)}>
            <Link2 /> Link {serviceId ? "agent" : "printer or station"}
          </Button>
          {sources.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setInventory(true)}
            >
              <Network /> Link from{" "}
              {sources.length === 1 ? sources[0].label : "inventory"}
            </Button>
          )}
        </div>
      )}
      {inventory && (
        <InventoryDialog
          assetId={assetId}
          serviceId={serviceId}
          onClose={() => setInventory(false)}
        />
      )}
      {picking && (
        <PickDialog
          assetId={assetId}
          serviceId={serviceId}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  )
}

function SourceLink({
  type,
  id,
  children,
}: {
  type: ObjectType
  id: string
  children: React.ReactNode
}) {
  const className = "font-medium underline-offset-4 hover:underline"
  if (type === "printer")
    return (
      <Link
        to="/printer-dashboard/$printerId"
        params={{ printerId: id }}
        className={className}
      >
        {children}
      </Link>
    )
  return (
    <Link to={type === "device" ? "/devices" : "/agents"} className={className}>
      {children}
    </Link>
  )
}

function LinkRow({
  item,
  actions,
}: {
  item: ExternalLinkPublic
  actions: React.ReactNode
}) {
  const internal = item.system === "internal"
  const type = item.object_type as ObjectType
  const Icon = internal ? (objectIcons[type] ?? Boxes) : Network
  const details = item.details
  const kind = internal ? (objectLabels[type] ?? item.object_type) : item.label
  return (
    <li className="flex items-center gap-2 p-2">
      <Icon
        className="size-4 shrink-0 text-muted-foreground"
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-muted-foreground">{kind}</span>
          {!item.missing && !internal && item.url ? (
            <ExternalSourceLink url={item.url}>{item.name}</ExternalSourceLink>
          ) : !item.missing && details ? (
            <SourceLink type={type} id={item.external_id}>
              {item.name}
            </SourceLink>
          ) : (
            <span className="font-medium">{item.name}</span>
          )}
          {item.missing && <Badge variant="danger">deleted</Badge>}
          {details && !details.active && !item.missing && (
            <Badge variant="secondary">inactive</Badge>
          )}
        </div>
        {details && (
          <p className="text-xs text-muted-foreground">
            {[
              details.detail && !internal ? details.detail : null,
              [details.manufacturer, details.model].filter(Boolean).join(" "),
              details.platform,
              details.hostname && details.hostname !== item.name
                ? `host ${details.hostname}`
                : null,
              details.serial ? `S/N ${details.serial}` : null,
              details.version ? `version ${details.version}` : null,
              details.location,
              details.address,
              details.status && !internal && details.status !== "active"
                ? details.status
                : null,
              details.print_jobs != null
                ? `${details.print_jobs} jobs, ${details.print_hours} h printed`
                : null,
              details.last_seen_at
                ? `last seen ${ago(details.last_seen_at)}`
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        )}
      </div>
      {actions}
    </li>
  )
}

/** Choose an unlinked printer/station (assets) or agent (services). */
function PickDialog({
  assetId,
  serviceId,
  onClose,
}: {
  assetId?: string
  serviceId?: string
  onClose: () => void
}) {
  const candidates = useQuery(assetsLinkCandidatesOptions())
  const [choice, setChoice] = useState("")
  const fitting = (candidates.data?.data ?? []).filter(
    (item) => isService(item.object_type) === Boolean(serviceId),
  )
  const save = useAssetMutation(
    () => {
      const [objectType, externalId] = choice.split(":") as [ObjectType, string]
      return AssetsService.createLink({
        body: {
          object_type: objectType,
          external_id: externalId,
          asset_id: assetId ?? null,
          service_id: serviceId ?? null,
        },
      })
    },
    "Linked",
    onClose,
  )
  return (
    <EditDialog
      title={serviceId ? "Link agent" : "Link printer or station"}
      description="Only objects you may see and that are not linked yet are listed."
      pending={save.isPending}
      submitLabel="Link"
      onSubmit={() => {
        if (choice) save.mutate(undefined)
      }}
      onClose={onClose}
    >
      <SelectField
        id="link-object"
        label={serviceId ? "Agent" : "Printer or station"}
        value={choice}
        onChange={setChoice}
        options={[
          { value: "", label: candidates.isPending ? "Loading…" : "Choose" },
          ...fitting.map((item) => ({
            value: `${item.object_type}:${item.external_id}`,
            label: item.name,
            description: [objectLabels[item.object_type], item.model]
              .filter(Boolean)
              .join(" · "),
          })),
        ]}
      />
    </EditDialog>
  )
}

/** Hint in the asset list: printers, stations and agents not recorded yet. */
export function UnrecordedNotice() {
  const { can } = useAuth()
  const candidates = useQuery({
    ...assetsLinkCandidatesOptions(),
    enabled: can("assets:write"),
  })
  const [open, setOpen] = useState(false)
  const [recording, setRecording] = useState<LinkCandidate | null>(null)
  const items = candidates.data?.data ?? []
  if (!items.length) return null
  const counts = (["printer", "device", "agent"] as const)
    .map((type) => {
      const count = items.filter((item) => item.object_type === type).length
      const noun = { printer: "printer", device: "station", agent: "agent" }[
        type
      ]
      return count ? `${count} ${noun}${count === 1 ? "" : "s"}` : null
    })
    .filter(Boolean)
    .join(", ")
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 rounded-md border border-dashed p-3 text-sm">
        <span>
          Not recorded yet: {counts}. Recording adds purchase, location,
          warranty and dependencies.
        </span>
        <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
          Review
        </Button>
      </div>
      {open && (
        <EditDialog
          title="Not recorded yet"
          description="Printers and stations become assets, agents services."
          pending={false}
          submitLabel="Done"
          onSubmit={() => {
            setOpen(false)
          }}
          onClose={() => setOpen(false)}
        >
          <ul className="divide-y rounded-md border text-sm">
            {items.map((item) => {
              const Icon = objectIcons[item.object_type]
              return (
                <li
                  key={`${item.object_type}:${item.external_id}`}
                  className="flex items-center gap-2 p-2"
                >
                  <Icon
                    className="size-4 shrink-0 text-muted-foreground"
                    aria-hidden="true"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{item.name}</div>
                    <div className="text-xs text-muted-foreground">
                      {[objectLabels[item.object_type], item.detail, item.model]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setRecording(item)}
                  >
                    Record
                  </Button>
                </li>
              )
            })}
          </ul>
          {/* Nested so opening it keeps this list open. */}
          {recording && (
            <RecordDialog
              candidate={recording}
              onClose={() => setRecording(null)}
            />
          )}
        </EditDialog>
      )}
    </>
  )
}

/**
 * On printer, station and agent pages: link to the asset or service, or
 * "Record as asset". Hidden without assets:read.
 */
export function AssetLinkButton({
  objectType,
  objectId,
  name,
}: {
  objectType: ObjectType
  objectId: string
  name: string
}) {
  const { can } = useAuth()
  const [recording, setRecording] = useState(false)
  const link = useQuery({
    ...assetsLookupLinkOptions({
      query: { object_type: objectType, external_id: objectId },
    }),
    enabled: can("assets:read"),
  })
  if (!can("assets:read") || link.isPending) return null
  const found = link.data
  if (found?.asset_id)
    return (
      <Button asChild size="sm" variant="outline">
        <Link to="/assets/$assetId" params={{ assetId: found.asset_id }}>
          <Boxes /> Asset
        </Link>
      </Button>
    )
  if (found?.service_id)
    return (
      <Button asChild size="sm" variant="outline">
        <Link
          to="/assets"
          search={{ tab: "services", service: found.service_id }}
        >
          <Boxes /> Service
        </Link>
      </Button>
    )
  if (!can("assets:write")) return null
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => setRecording(true)}>
        <Boxes /> Record as {isService(objectType) ? "service" : "asset"}
      </Button>
      {recording && (
        <RecordDialog
          candidate={{
            object_type: objectType,
            external_id: objectId,
            name,
          }}
          onClose={() => setRecording(false)}
        />
      )}
    </>
  )
}

/**
 * For printer, station and agent lists: the asset or service of every
 * linked object of the type (one request), keyed by object id. Empty
 * without assets:read.
 */
export function useLinkTargets(objectType: ObjectType) {
  const { can } = useAuth()
  const targets = useQuery({
    ...assetsLinkTargetsOptions({ query: { object_type: objectType } }),
    enabled: can("assets:read"),
  })
  return new Map(
    (targets.data ?? []).map((item) => [item.external_id, item] as const),
  )
}

/** Small link to the asset or service, next to an object's name. */
export function LinkTargetChip({ target }: { target?: LinkTarget }) {
  if (!target) return null
  const className =
    "inline-flex max-w-full items-center gap-1 text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
  const label = target.target_name || (target.asset_id ? "Asset" : "Service")
  const content = (
    <>
      <Boxes className="size-3 shrink-0" aria-hidden="true" />
      <span className="truncate">{label}</span>
    </>
  )
  return target.asset_id ? (
    <Link
      to="/assets/$assetId"
      params={{ assetId: target.asset_id }}
      className={className}
      title={`Asset: ${label}`}
    >
      {content}
    </Link>
  ) : (
    <Link
      to="/assets"
      search={{ tab: "services", service: target.service_id ?? undefined }}
      className={className}
      title={`Service: ${label}`}
    >
      {content}
    </Link>
  )
}

/**
 * Row action "Record as asset/service" for objects without a link, and the
 * dialog it opens (render `dialog` once in the list).
 */
export function useRecordAction(objectType: ObjectType) {
  const { can } = useAuth()
  const [recording, setRecording] = useState<Pick<
    LinkCandidate,
    "object_type" | "external_id" | "name"
  > | null>(null)
  const action = (
    id: string,
    name: string,
    target: LinkTarget | undefined,
  ): RowAction => ({
    label: `Record as ${isService(objectType) ? "service" : "asset"}`,
    icon: <Boxes />,
    hidden: Boolean(target) || !can("assets:write"),
    onSelect: () =>
      setRecording({ object_type: objectType, external_id: id, name }),
  })
  const dialog = recording ? (
    <RecordDialog candidate={recording} onClose={() => setRecording(null)} />
  ) : null
  return { action, dialog }
}
