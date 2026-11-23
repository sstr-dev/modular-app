import { useMutation } from "@tanstack/react-query"
import { FileDown } from "lucide-react"
import { downloadBlob } from "@/components/Common/CsvExportButton"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export type ExportFormat = "csv" | "xlsx"

const TABLE_FORMATS = [
  { value: "xlsx", label: "Excel (.xlsx)" },
  { value: "csv", label: "CSV" },
] as const

/**
 * "Export" button (default: Excel and CSV); `fetch` requests the file as a
 * blob, the format is also the file extension.
 */
export function ExportMenu<F extends string = ExportFormat>({
  name,
  fetch,
  formats = TABLE_FORMATS as unknown as { value: F; label: string }[],
}: {
  /** File name without date and extension, e.g. "assets". */
  name: string
  fetch: (format: F) => Promise<unknown>
  formats?: { value: F; label: string }[]
}) {
  const { showErrorToast } = useCustomToast()
  const download = useMutation({
    mutationFn: async (format: F) => {
      const blob = (await fetch(format)) as Blob
      downloadBlob(
        blob,
        `${name}-${new Date().toISOString().slice(0, 10)}.${format}`,
      )
    },
    onError: handleError.bind(showErrorToast),
  })
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" disabled={download.isPending}>
          <FileDown /> {download.isPending ? "Exporting…" : "Export"}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {formats.map((format) => (
          <DropdownMenuItem
            key={format.value}
            onSelect={() => download.mutate(format.value)}
          >
            {format.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
