import { useQueryClient } from "@tanstack/react-query"
import { PrintersService } from "@/client"
import { printersListGroupsQueryKey } from "@/client/@tanstack/react-query.gen"
import { CsvImport } from "@/components/Common/CsvImport"

/** CSV import of printers for superusers. */
export function PrinterImport({ onImported }: { onImported: () => void }) {
  const cache = useQueryClient()
  return (
    <CsvImport
      title="Import printers from CSV"
      noun="printers"
      description={
        <>
          Header row with <code>name</code> (required) and optionally{" "}
          <code>provider</code> (moonraker, octoprint, prusalink),{" "}
          <code>url</code> or <code>ip</code>, <code>api_key</code>,{" "}
          <code>group</code>, <code>model</code>, <code>notes</code>. Separated
          by comma, semicolon or tab. Existing names are skipped. Agents are
          assigned afterwards under Agents.
        </>
      }
      upload={async (file, dryRun) =>
        (
          await PrintersService.importPrinters({
            body: { file },
            query: { dry_run: dryRun },
          })
        ).data
      }
      onImported={() => {
        void cache.invalidateQueries({ queryKey: printersListGroupsQueryKey() })
        onImported()
      }}
    />
  )
}
