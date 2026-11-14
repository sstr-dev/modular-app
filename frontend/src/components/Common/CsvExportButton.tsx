import { useMutation } from "@tanstack/react-query"
import { FileDown } from "lucide-react"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export function downloadBlob(data: Blob, name: string) {
  const url = URL.createObjectURL(data)
  const link = document.createElement("a")
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

/** Downloads a CSV export; `fetch` requests the file as a blob. */
export function CsvExportButton({
  name,
  fetch,
  label = "Export CSV",
}: {
  name: string
  fetch: () => Promise<unknown>
  label?: string
}) {
  const { showErrorToast } = useCustomToast()
  const download = useMutation({
    mutationFn: async () => (await fetch()) as Blob,
    onSuccess: (data) =>
      downloadBlob(
        data,
        `${name}-${new Date().toISOString().slice(0, 10)}.csv`,
      ),
    onError: handleError.bind(showErrorToast),
  })
  return (
    <LoadingButton
      variant="outline"
      loading={download.isPending}
      onClick={() => download.mutate()}
    >
      <FileDown />
      {label}
    </LoadingButton>
  )
}
