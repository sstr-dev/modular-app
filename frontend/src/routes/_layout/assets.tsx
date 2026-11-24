import { createFileRoute } from "@tanstack/react-router"
import { Boxes } from "lucide-react"
import {
  type AssetFilters,
  AssetList,
  parseAssetFilters,
} from "@/components/Assets/AssetList"
import { CompaniesPanel } from "@/components/Assets/Companies"
import { ConsumablesPanel } from "@/components/Assets/Consumables"
import { ContractsPanel } from "@/components/Assets/Contracts"
import { FieldSetsPanel } from "@/components/Assets/FieldSets"
import { LicensesPanel } from "@/components/Assets/Licenses"
import { LocationsPanel } from "@/components/Assets/Locations"
import { PeoplePanel } from "@/components/Assets/People"
import { ServicesPanel } from "@/components/Assets/Services"
import { TypesPanel } from "@/components/Assets/Types"
import { AccessNotice } from "@/components/Common/Notice"
import { PageHeader } from "@/components/Common/PageHeader"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"

const TABS = [
  "assets",
  "locations",
  "companies",
  "people",
  "licenses",
  "consumables",
  "contracts",
  "services",
  "types",
  "fields",
] as const
type Tab = (typeof TABS)[number]

type Search = AssetFilters & { tab?: Tab; service?: string }

export const Route = createFileRoute("/_layout/assets")({
  staticData: { breadcrumb: "Assets" },
  component: Assets,
  validateSearch: (search: Record<string, unknown>): Search => ({
    tab: TABS.includes(search.tab as Tab) ? (search.tab as Tab) : undefined,
    ...parseAssetFilters(search),
    service:
      typeof search.service === "string" && search.service
        ? search.service.slice(0, 128)
        : undefined,
  }),
  head: () => ({ meta: [{ title: "Assets" }] }),
})

function Assets() {
  const { can } = useAuth()
  const { tab = "assets", service, ...filters } = Route.useSearch()
  const navigate = Route.useNavigate()
  if (!can("assets:read"))
    return (
      <AccessNotice title="No access">
        Viewing assets needs the permission assets:read.
      </AccessNotice>
    )
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          <>
            <Boxes aria-hidden="true" /> Assets
          </>
        }
        description="Devices, infrastructure and their lifecycle, with locations, people and companies."
      />
      <Tabs
        value={tab}
        onValueChange={(next) =>
          void navigate({
            search: (previous) => ({
              ...previous,
              tab: next === "assets" ? undefined : (next as Tab),
              service: undefined,
            }),
          })
        }
      >
        <TabsList className="flex-wrap">
          <TabsTrigger value="assets">Assets</TabsTrigger>
          <TabsTrigger value="locations">Locations</TabsTrigger>
          <TabsTrigger value="companies">Companies</TabsTrigger>
          <TabsTrigger value="people">People</TabsTrigger>
          <TabsTrigger value="licenses">Licenses</TabsTrigger>
          <TabsTrigger value="consumables">Consumables</TabsTrigger>
          <TabsTrigger value="contracts">Contracts</TabsTrigger>
          <TabsTrigger value="services">Services</TabsTrigger>
          <TabsTrigger value="types">Types &amp; models</TabsTrigger>
          {can("assets:manage") && (
            <TabsTrigger value="fields">Custom fields</TabsTrigger>
          )}
        </TabsList>
        <TabsContent value="assets" className="pt-4">
          <AssetList
            filters={filters}
            onFiltersChange={(next) =>
              void navigate({ search: { ...next, tab: undefined } })
            }
          />
        </TabsContent>
        <TabsContent value="locations" className="pt-4">
          <LocationsPanel />
        </TabsContent>
        <TabsContent value="companies" className="pt-4">
          <CompaniesPanel />
        </TabsContent>
        <TabsContent value="people" className="pt-4">
          <PeoplePanel />
        </TabsContent>
        <TabsContent value="licenses" className="pt-4">
          <LicensesPanel />
        </TabsContent>
        <TabsContent value="consumables" className="pt-4">
          <ConsumablesPanel />
        </TabsContent>
        <TabsContent value="contracts" className="pt-4">
          <ContractsPanel />
        </TabsContent>
        <TabsContent value="services" className="pt-4">
          <ServicesPanel
            openId={service}
            onOpenChange={(id) =>
              void navigate({
                search: (previous) => ({ ...previous, service: id }),
              })
            }
          />
        </TabsContent>
        <TabsContent value="types" className="pt-4">
          <TypesPanel />
        </TabsContent>
        {can("assets:manage") && (
          <TabsContent value="fields" className="pt-4">
            <FieldSetsPanel />
          </TabsContent>
        )}
      </Tabs>
    </div>
  )
}
