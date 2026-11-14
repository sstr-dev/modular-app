import { useQuery } from "@tanstack/react-query"
import { type PrinterEnergy, PrintersService } from "@/client"
import useAuth from "@/hooks/useAuth"

/** Live smart-plug values by printer id; empty without Home Assistant. */
export function usePrinterEnergy(): Map<string, PrinterEnergy> {
  const { can } = useAuth()
  const { data } = useQuery({
    queryKey: ["printer-dashboard", "energy"],
    queryFn: async ({ signal }) =>
      (await PrintersService.readLiveEnergy({ signal })).data,
    enabled: can("printers:read"),
    refetchInterval: 10_000,
    // Power is optional information: never block or alert on failures.
    retry: false,
  })
  return new Map((data ?? []).map((item) => [item.printer_id, item]))
}
