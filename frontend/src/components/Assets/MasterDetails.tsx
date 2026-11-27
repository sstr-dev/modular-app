import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { ExternalLink, Pencil } from "lucide-react"
import type { ReactNode } from "react"
import type { CompanyPublic, LocationPublic, PersonPublic } from "@/client"
import {
  assetsListAssetsOptions,
  assetsListContractsOptions,
  assetsListLicensesOptions,
  assetsListPeopleOptions,
  assetsListServicesOptions,
} from "@/client/@tanstack/react-query.gen"
import { DetailPanel } from "@/components/Common/DetailPanel"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"
import { AssetStatusBadge } from "./AssetLifecycle"
import {
  companyRoles,
  locationKinds,
  locationPaths,
  useAssetLookups,
} from "./common"
import { CustomFieldsSection } from "./ExtraFields"
import { CompanyLogo } from "./Thumbs"

const PREVIEW = 20

function Facts({ items }: { items: [string, ReactNode][] }) {
  const shown = items.filter(([, value]) => value != null && value !== "")
  if (!shown.length) return null
  return (
    <dl className="grid grid-cols-2 gap-3 text-sm">
      {shown.map(([label, value]) => (
        <div key={label}>
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="break-words">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

const external = (href: string, text: string) => (
  <a
    href={href}
    target="_blank"
    rel="noreferrer"
    className="inline-flex items-center gap-1 underline-offset-4 hover:underline"
  >
    {text} <ExternalLink className="size-3" aria-hidden="true" />
  </a>
)

function Header({
  canEdit,
  onEdit,
  children,
}: {
  canEdit: boolean
  onEdit: () => void
  children?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {children}
      {canEdit && (
        <Button
          size="sm"
          variant="outline"
          className="ml-auto"
          onClick={onEdit}
        >
          <Pencil /> Edit
        </Button>
      )}
    </div>
  )
}

/** Assets matching a list filter: first entries and a link to all. */
function AssetPreview({
  query,
  search,
  empty,
}: {
  query: { person_id?: string; location_id?: string; manufacturer_id?: string }
  search: { person?: string; location?: string; manufacturer?: string }
  empty: string
}) {
  const assets = useQuery(
    assetsListAssetsOptions({
      query: { ...query, limit: PREVIEW, sort: "name" },
    }),
  )
  const items = assets.data?.data ?? []
  if (assets.isPending)
    return <p className="text-sm text-muted-foreground">Loading assets…</p>
  if (!items.length)
    return <p className="text-sm text-muted-foreground">{empty}</p>
  return (
    <div className="space-y-2">
      <ul className="space-y-1 text-sm">
        {items.map((asset) => (
          <li key={asset.id} className="flex flex-wrap items-center gap-2">
            <Link
              to="/assets/$assetId"
              params={{ assetId: asset.id }}
              className="underline-offset-4 hover:underline"
            >
              {asset.name}
            </Link>
            <span className="text-muted-foreground">{asset.type_name}</span>
            <AssetStatusBadge status={asset.status} />
          </li>
        ))}
      </ul>
      <Link
        to="/assets"
        search={search}
        className="text-sm underline-offset-4 hover:underline"
      >
        {(assets.data?.count ?? 0) > items.length
          ? `Show all ${assets.data?.count} assets`
          : "Open in the asset list"}
      </Link>
    </div>
  )
}

export function CompanyDetail({
  company,
  onClose,
  onEdit,
}: {
  company: CompanyPublic
  onClose: () => void
  onEdit: () => void
}) {
  const { can } = useAuth()
  const people = useQuery(
    assetsListPeopleOptions({ query: { company_id: company.id, limit: 50 } }),
  )
  const contracts = useQuery(
    assetsListContractsOptions({
      query: { company_id: company.id, limit: 50 },
    }),
  )
  return (
    <DetailPanel
      open
      onOpenChange={(open) => !open && onClose()}
      title={company.name}
      description={
        company.roles
          .map(
            (role) => companyRoles[role as keyof typeof companyRoles] ?? role,
          )
          .join(" · ") || "Company"
      }
    >
      <Header canEdit={can("assets:write")} onEdit={onEdit}>
        <CompanyLogo
          companyId={company.id}
          hasLogo={company.has_logo}
          className="size-12"
        />
        {!company.active && <Badge variant="secondary">inactive</Badge>}
      </Header>
      <Facts
        items={[
          [
            "Website",
            company.website && external(company.website, company.website),
          ],
          [
            "Support portal",
            company.support_url && external(company.support_url, "Open"),
          ],
          [
            "Support email",
            company.support_email && (
              <a
                href={`mailto:${company.support_email}`}
                className="underline-offset-4 hover:underline"
              >
                {company.support_email}
              </a>
            ),
          ],
          [
            "Support phone",
            company.support_phone && (
              <a
                href={`tel:${company.support_phone.replace(/\s/g, "")}`}
                className="underline-offset-4 hover:underline"
              >
                {company.support_phone}
              </a>
            ),
          ],
          ["Customer number", company.customer_number],
        ]}
      />
      {company.notes && (
        <p className="whitespace-pre-wrap text-sm">{company.notes}</p>
      )}
      <CustomFieldsSection entity="company" values={company.extra_fields} />
      <h3 className="font-medium">Contacts</h3>
      {people.data?.count ? (
        <ul className="space-y-1 text-sm">
          {people.data.data.map((person) => (
            <li key={person.id}>
              {person.display_name}
              {(person.email || person.phone) && (
                <span className="text-muted-foreground">
                  {" "}
                  · {[person.email, person.phone].filter(Boolean).join(" · ")}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No contacts.</p>
      )}
      <h3 className="font-medium">Contracts</h3>
      {contracts.data?.count ? (
        <ul className="space-y-1 text-sm">
          {contracts.data.data.map((contract) => (
            <li key={contract.id}>
              {contract.name}
              <span className="text-muted-foreground">
                {" "}
                · {contract.status}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No contracts.</p>
      )}
      <h3 className="font-medium">Assets made by {company.name}</h3>
      <AssetPreview
        query={{ manufacturer_id: company.id }}
        search={{ manufacturer: company.id }}
        empty="No assets from this manufacturer."
      />
    </DetailPanel>
  )
}

export function PersonDetail({
  person,
  companyName,
  onClose,
  onEdit,
}: {
  person: PersonPublic
  companyName?: string
  onClose: () => void
  onEdit: () => void
}) {
  const { can } = useAuth()
  const licenses = useQuery(
    assetsListLicensesOptions({ query: { person_id: person.id, limit: 50 } }),
  )
  const services = useQuery(
    assetsListServicesOptions({
      query: { owner_person_id: person.id, limit: 50 },
    }),
  )
  return (
    <DetailPanel
      open
      onOpenChange={(open) => !open && onClose()}
      title={person.display_name}
      description={
        [person.department, companyName].filter(Boolean).join(" · ") || "Person"
      }
    >
      <Header canEdit={can("assets:write")} onEdit={onEdit}>
        {!person.active && <Badge variant="secondary">inactive</Badge>}
        {person.user_id && <Badge variant="outline">App user</Badge>}
      </Header>
      <Facts
        items={[
          [
            "Email",
            person.email && (
              <a
                href={`mailto:${person.email}`}
                className="underline-offset-4 hover:underline"
              >
                {person.email}
              </a>
            ),
          ],
          [
            "Phone",
            person.phone && (
              <a
                href={`tel:${person.phone.replace(/\s/g, "")}`}
                className="underline-offset-4 hover:underline"
              >
                {person.phone}
              </a>
            ),
          ],
          ["Department", person.department],
          ["Company", companyName],
        ]}
      />
      <CustomFieldsSection entity="person" values={person.extra_fields} />
      <h3 className="font-medium">Assigned assets</h3>
      <AssetPreview
        query={{ person_id: person.id }}
        search={{ person: person.id }}
        empty="No assets assigned."
      />
      <h3 className="font-medium">Licenses</h3>
      {licenses.data?.count ? (
        <ul className="space-y-1 text-sm">
          {licenses.data.data.map((license) => (
            <li key={license.id}>
              {license.name}
              {license.product_name && (
                <span className="text-muted-foreground">
                  {" "}
                  · {license.product_name}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No licenses assigned.</p>
      )}
      <h3 className="font-medium">Responsible for services</h3>
      {services.data?.count ? (
        <ul className="space-y-1 text-sm">
          {services.data.data.map((service) => (
            <li key={service.id}>
              <Link
                to="/assets"
                search={{ tab: "services", service: service.id }}
                className="underline-offset-4 hover:underline"
              >
                {service.name}
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No services.</p>
      )}
    </DetailPanel>
  )
}

export function LocationDetail({
  location,
  onClose,
  onEdit,
}: {
  location: LocationPublic
  onClose: () => void
  onEdit: () => void
}) {
  const { can } = useAuth()
  const { locations, companies } = useAssetLookups()
  const all = locations.data?.data ?? []
  const paths = locationPaths(all)
  const children = all.filter((item) => item.parent_id === location.id)
  const operator = companies.data?.data.find(
    (item) => item.id === location.company_id,
  )
  return (
    <DetailPanel
      open
      onOpenChange={(open) => !open && onClose()}
      title={location.name}
      description={paths.get(location.id) ?? location.name}
    >
      <Header canEdit={can("assets:write")} onEdit={onEdit}>
        <Badge variant="outline">
          {locationKinds[location.kind as keyof typeof locationKinds] ??
            location.kind}
        </Badge>
      </Header>
      <Facts
        items={[
          ["Operated by", operator?.name],
          ["Assets here", String(location.asset_count)],
        ]}
      />
      {location.description && (
        <p className="whitespace-pre-wrap text-sm">{location.description}</p>
      )}
      <CustomFieldsSection entity="location" values={location.extra_fields} />
      {children.length > 0 && (
        <>
          <h3 className="font-medium">Inside</h3>
          <ul className="space-y-1 text-sm">
            {children.map((child) => (
              <li key={child.id}>
                {child.name}
                <span className="text-muted-foreground">
                  {" "}
                  ·{" "}
                  {locationKinds[child.kind as keyof typeof locationKinds] ??
                    child.kind}
                  {child.asset_count ? ` · ${child.asset_count} assets` : ""}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      <h3 className="font-medium">Assets</h3>
      <AssetPreview
        query={{ location_id: location.id }}
        search={{ location: location.id }}
        empty="No assets at this location."
      />
    </DetailPanel>
  )
}
