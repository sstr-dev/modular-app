import { createFileRoute, redirect } from "@tanstack/react-router"

import { UsersService } from "@/client"
import { PageHeader } from "@/components/Common/PageHeader"
import { DeviceList } from "@/components/Devices/DeviceList"
import { FirmwareFiles } from "@/components/Devices/FirmwareFiles"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"

type Tab = "devices" | "firmware"

export const Route = createFileRoute("/_layout/devices")({
  staticData: { breadcrumb: "Devices" },
  component: Devices,
  validateSearch: (search: Record<string, unknown>): { tab: Tab } => ({
    tab: search.tab === "firmware" ? "firmware" : "devices",
  }),
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Devices" }],
  }),
})

function Devices() {
  const { tab } = Route.useSearch()
  const navigate = Route.useNavigate()
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Devices"
        description="Spool stations and other LAN devices that report to this server, and their firmware."
      />
      <Tabs
        value={tab}
        onValueChange={(value) => {
          if (value === "devices" || value === "firmware") {
            void navigate({ search: { tab: value } })
          }
        }}
        className="gap-6"
      >
        <TabsList aria-label="Device sections">
          <TabsTrigger value="devices">Devices</TabsTrigger>
          <TabsTrigger value="firmware">Firmware</TabsTrigger>
        </TabsList>
        <TabsContent value="devices">
          <DeviceList />
        </TabsContent>
        <TabsContent value="firmware">
          <FirmwareFiles />
        </TabsContent>
      </Tabs>
    </div>
  )
}
