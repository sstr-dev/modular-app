import { useMutation, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { Plus, Spool, Trash2 } from "lucide-react"
import { useState } from "react"
import {
  FilamentsService,
  type FilamentTypePublic,
  PrintersService,
  UsersService,
} from "@/client"
import { filamentsReadLibraryQueryKey } from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { CsvExportButton } from "@/components/Common/CsvExportButton"
import { EmptyState } from "@/components/Common/EmptyState"
import { IconButton } from "@/components/Common/IconButton"
import { PageHeader } from "@/components/Common/PageHeader"
import { QueryState } from "@/components/Common/QueryState"
import {
  Swatch,
  useFilamentLibrary,
} from "@/components/Printers/Filament/Filament"
import { FilamentProfiles } from "@/components/Printers/Filament/FilamentProfiles"
import { InventorySwitch } from "@/components/Printers/Inventory/InventorySwitch"
import {
  SpoolInventoryPanel,
  useInventoryStatus,
} from "@/components/Printers/Inventory/SpoolInventory"
import { PendingUsagePanel } from "@/components/Printers/Inventory/SpoolWeights"
import { Badge } from "@/components/ui/badge"
import { cardVariants } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

const TABS = ["spools", "profiles", "materials", "pending", "switch"] as const
type Tab = (typeof TABS)[number]

export const Route = createFileRoute("/_layout/filaments")({
  staticData: { breadcrumb: "Filament library" },
  component: Filaments,
  validateSearch: (search: Record<string, unknown>): { tab?: Tab } => ({
    tab: TABS.includes(search.tab as Tab) ? (search.tab as Tab) : undefined,
  }),
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "Filament library" }] }),
})

function useLibraryMutation<T>(
  mutationFn: (value: T) => Promise<unknown>,
  message: string,
  onDone?: () => void,
) {
  const cache = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  return useMutation({
    mutationFn,
    onSuccess: () => {
      showSuccessToast(message)
      onDone?.()
      void cache.invalidateQueries({ queryKey: filamentsReadLibraryQueryKey() })
    },
    onError: handleError.bind(showErrorToast),
  })
}

function Filaments() {
  const { tab = "spools" } = Route.useSearch()
  const navigate = Route.useNavigate()
  const status = useInventoryStatus()
  const pending = status.data?.pending_usage ?? 0
  const foreign = status.data?.foreign_references ?? 0
  return (
    <div className="space-y-6">
      <PageHeader
        title="Filament library"
        description="Spools, filament profiles with print settings, and the materials and colors operators record as loaded on a printer."
        actions={
          <CsvExportButton
            name="filaments"
            fetch={async () =>
              (await PrintersService.exportFilaments({ responseType: "blob" }))
                .data
            }
          />
        }
      />
      <Tabs
        value={tab}
        onValueChange={(value) =>
          void navigate({ search: { tab: value as Tab }, replace: true })
        }
      >
        <TabsList className="h-auto flex-wrap">
          <TabsTrigger value="spools">
            {status.data?.label ?? "Spools"}
          </TabsTrigger>
          <TabsTrigger value="profiles">Profiles</TabsTrigger>
          <TabsTrigger value="materials">Materials &amp; colors</TabsTrigger>
          <TabsTrigger value="pending">
            Pending usage
            {pending > 0 && (
              <Badge variant="warning" className="ml-1.5">
                {pending}
              </Badge>
            )}
          </TabsTrigger>
          <TabsTrigger value="switch">
            Switch inventory
            {foreign > 0 && (
              <Badge variant="warning" className="ml-1.5">
                {foreign}
              </Badge>
            )}
          </TabsTrigger>
        </TabsList>
        <TabsContent value="spools" className="pt-4">
          <SpoolInventoryPanel />
        </TabsContent>
        <TabsContent value="profiles" className="pt-4">
          <FilamentProfiles />
        </TabsContent>
        <TabsContent value="materials" className="space-y-6 pt-4">
          <Materials />
        </TabsContent>
        <TabsContent value="pending" className="pt-4">
          <PendingUsagePanel showEmpty />
        </TabsContent>
        <TabsContent value="switch" className="pt-4">
          <InventorySwitch />
        </TabsContent>
      </Tabs>
    </div>
  )
}

/** Materials and named colors with price, density and low-stock threshold. */
function Materials() {
  const library = useFilamentLibrary()
  const confirm = useConfirm()
  const [typeName, setTypeName] = useState("")
  const addType = useLibraryMutation(
    (name: string) => FilamentsService.createType({ body: { name } }),
    "Filament type added",
    () => setTypeName(""),
  )
  const deleteType = useLibraryMutation(
    (id: string) => FilamentsService.deleteType({ path: { type_id: id } }),
    "Filament type deleted",
  )
  const deleteColor = useLibraryMutation(
    (id: string) => FilamentsService.deleteColor({ path: { color_id: id } }),
    "Color deleted",
  )
  return (
    <>
      <form
        className="flex max-w-md items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          if (typeName.trim()) addType.mutate(typeName.trim())
        }}
      >
        <div className="flex-1 space-y-2">
          <Label htmlFor="filament-type">New material</Label>
          <Input
            id="filament-type"
            value={typeName}
            maxLength={64}
            placeholder="e.g. PLA, PETG, ASA"
            onChange={(event) => setTypeName(event.target.value)}
          />
        </div>
        <LoadingButton
          type="submit"
          loading={addType.isPending}
          disabled={!typeName.trim()}
        >
          <Plus /> Add material
        </LoadingButton>
      </form>
      <QueryState
        pending={library.isPending}
        error={library.isError}
        loadingMessage="Loading filament library…"
        errorMessage="Unable to load the filament library."
        onRetry={() => void library.refetch()}
      />
      {library.data?.types.length === 0 && (
        <EmptyState
          icon={Spool}
          title="No materials yet"
          description="Add the materials you print with, then their colors."
        />
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {library.data?.types.map((type) => (
          <section
            key={type.id}
            aria-label={type.name}
            className={cardVariants({ className: "space-y-4 p-4" })}
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-semibold">{type.name}</h2>
              <IconButton
                label={`Delete ${type.name}`}
                disabled={deleteType.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      title: `Delete ${type.name}?`,
                      description:
                        "Its colors are deleted too. Printers keep the recorded name until changed.",
                      confirmLabel: "Delete material",
                      destructive: true,
                    })
                  )
                    deleteType.mutate(type.id)
                }}
              >
                <Trash2 />
              </IconButton>
            </div>
            <ul className="space-y-2">
              {library.data?.colors
                .filter((color) => color.type_id === type.id)
                .map((color) => (
                  <li
                    key={color.id}
                    className="flex items-center justify-between gap-2 text-sm"
                  >
                    <span className="inline-flex items-center gap-2">
                      <Swatch hex={color.hex_color} />
                      {color.name}
                      {color.hex_color && (
                        <span className="font-mono text-xs text-muted-foreground">
                          {color.hex_color}
                        </span>
                      )}
                    </span>
                    <IconButton
                      label={`Delete ${color.name}`}
                      disabled={deleteColor.isPending}
                      onClick={() => deleteColor.mutate(color.id)}
                    >
                      <Trash2 />
                    </IconButton>
                  </li>
                ))}
            </ul>
            <MaterialCosts type={type} />
            <AddColor typeId={type.id} typeName={type.name} />
          </section>
        ))}
      </div>
    </>
  )
}

const optionalNumber = (value: string) =>
  value.trim() === "" ? null : Number(value)

/** Price, density and low-stock threshold; blank uses the defaults. */
function MaterialCosts({ type }: { type: FilamentTypePublic }) {
  const initial = {
    price: type.price_per_kg?.toString() ?? "",
    density: type.density?.toString() ?? "",
    lowStock: type.low_stock_g?.toString() ?? "",
  }
  const [values, setValues] = useState(initial)
  const changed =
    values.price !== initial.price ||
    values.density !== initial.density ||
    values.lowStock !== initial.lowStock
  const save = useLibraryMutation(
    () =>
      FilamentsService.updateTypeCosts({
        path: { type_id: type.id },
        body: {
          price_per_kg: optionalNumber(values.price),
          density: optionalNumber(values.density),
          low_stock_g: optionalNumber(values.lowStock),
        },
      }),
    `${type.name} saved`,
  )
  return (
    <form
      className="flex items-end gap-2 border-t pt-4"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate(undefined)
      }}
    >
      <div className="flex-1 space-y-2">
        <Label htmlFor={`price-${type.id}`}>Price per kg</Label>
        <Input
          id={`price-${type.id}`}
          type="number"
          min={0}
          step="0.01"
          placeholder="Default"
          value={values.price}
          onChange={(event) =>
            setValues({ ...values, price: event.target.value })
          }
        />
      </div>
      <div className="flex-1 space-y-2">
        <Label htmlFor={`density-${type.id}`}>Density (g/cm³)</Label>
        <Input
          id={`density-${type.id}`}
          type="number"
          min={0.1}
          step="0.01"
          placeholder="Typical"
          value={values.density}
          onChange={(event) =>
            setValues({ ...values, density: event.target.value })
          }
        />
      </div>
      <div className="flex-1 space-y-2">
        <Label
          htmlFor={`low-stock-${type.id}`}
          title="Warn when a spool of this material drops to this weight; blank uses the inventory setting"
        >
          Low stock (g)
        </Label>
        <Input
          id={`low-stock-${type.id}`}
          type="number"
          min={0}
          step="10"
          placeholder="Default"
          value={values.lowStock}
          onChange={(event) =>
            setValues({ ...values, lowStock: event.target.value })
          }
        />
      </div>
      <LoadingButton
        type="submit"
        size="sm"
        variant="outline"
        loading={save.isPending}
        disabled={!changed}
      >
        Save
      </LoadingButton>
    </form>
  )
}

function AddColor({ typeId, typeName }: { typeId: string; typeName: string }) {
  const [name, setName] = useState("")
  const [hex, setHex] = useState("#808080")
  const add = useLibraryMutation(
    () =>
      FilamentsService.createColor({
        body: { type_id: typeId, name: name.trim(), hex_color: hex },
      }),
    "Color added",
    () => setName(""),
  )
  return (
    <form
      className="flex items-end gap-2 border-t pt-4"
      onSubmit={(event) => {
        event.preventDefault()
        if (name.trim()) add.mutate(undefined)
      }}
    >
      <div className="flex-1 space-y-2">
        <Label htmlFor={`color-${typeId}`}>New {typeName} color</Label>
        <Input
          id={`color-${typeId}`}
          value={name}
          maxLength={64}
          placeholder="e.g. Galaxy Black"
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <Input
        type="color"
        aria-label={`Swatch for new ${typeName} color`}
        className="w-12 p-1"
        value={hex}
        onChange={(event) => setHex(event.target.value)}
      />
      <LoadingButton
        type="submit"
        size="sm"
        loading={add.isPending}
        disabled={!name.trim()}
      >
        Add
      </LoadingButton>
    </form>
  )
}
