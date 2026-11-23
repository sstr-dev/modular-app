import { useMutation, useQuery } from "@tanstack/react-query"
import {
  Download,
  ExternalLink,
  FilePlus,
  FileText,
  Link2,
  Pencil,
  Unlink,
} from "lucide-react"
import { useState } from "react"
import { AssetsService, type DocumentPublic } from "@/client"
import {
  assetsListDocumentsOptions,
  assetsListTargetDocumentsOptions,
} from "@/client/@tanstack/react-query.gen"
import { useConfirm } from "@/components/Common/ConfirmProvider"
import { downloadBlob } from "@/components/Common/CsvExportButton"
import { QueryState } from "@/components/Common/QueryState"
import { RowActionsMenu } from "@/components/Common/RowActionsMenu"
import { SearchableSelect } from "@/components/Common/SearchableSelect"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/native-select"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useCustomToast from "@/hooks/useCustomToast"
import { formatBytes } from "@/lib/utils"
import { handleError } from "@/utils"
import { useAssetMutation } from "./common"
import { EditDialog } from "./EditDialog"
import type { AttachmentTarget } from "./Images"

type DocumentType = NonNullable<DocumentPublic["document_type"]>

export const documentTypes: Record<DocumentType, string> = {
  invoice: "Invoice",
  warranty: "Warranty",
  manual: "Manual",
  license: "License",
  contract: "Contract",
  other: "Other",
}

const date = (value: string | null) =>
  value ? new Date(`${value}T00:00:00`).toLocaleDateString() : null

function DocumentFields({
  idPrefix,
  title,
  setTitle,
  type,
  setType,
  day,
  setDay,
  titlePlaceholder,
}: {
  idPrefix: string
  title: string
  setTitle: (value: string) => void
  type: DocumentType | ""
  setType: (value: DocumentType | "") => void
  day: string
  setDay: (value: string) => void
  titlePlaceholder?: string
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="space-y-2 sm:col-span-2">
        <Label htmlFor={`${idPrefix}-title`}>Title</Label>
        <Input
          id={`${idPrefix}-title`}
          value={title}
          maxLength={255}
          placeholder={titlePlaceholder}
          onChange={(event) => setTitle(event.target.value)}
        />
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-type`}>Kind</Label>
        <NativeSelect
          id={`${idPrefix}-type`}
          value={type}
          onChange={(event) => setType(event.target.value as DocumentType | "")}
        >
          <option value="">—</option>
          {Object.entries(documentTypes).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </NativeSelect>
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-date`}>Date</Label>
        <Input
          id={`${idPrefix}-date`}
          type="date"
          value={day}
          onChange={(event) => setDay(event.target.value)}
        />
      </div>
    </div>
  )
}

type Mode = "upload" | "link" | "existing"

function AddDocumentDialog({
  target,
  targetId,
  attachedIds,
  onClose,
}: {
  target: AttachmentTarget
  targetId: string
  attachedIds: string[]
  onClose: () => void
}) {
  const [mode, setMode] = useState<Mode>("upload")
  const [file, setFile] = useState<File | null>(null)
  const [url, setUrl] = useState("")
  const [existing, setExisting] = useState("")
  const [title, setTitle] = useState("")
  const [type, setType] = useState<DocumentType | "">("")
  const [day, setDay] = useState("")
  const library = useQuery({
    ...assetsListDocumentsOptions({ query: { limit: 200 } }),
    enabled: mode === "existing",
  })
  const path = { target, target_id: targetId }
  const save = useAssetMutation(
    async () => {
      if (mode === "existing")
        return AssetsService.attachDocument({
          path: { ...path, document_id: existing },
        })
      return AssetsService.addDocument({
        path,
        body: {
          file: mode === "upload" ? (file ?? undefined) : undefined,
          url: mode === "link" ? url.trim() : undefined,
          title: title.trim() || undefined,
          document_type: type || undefined,
          document_date: day || undefined,
        },
      })
    },
    "Document added",
    onClose,
  )
  const ready =
    mode === "upload" ? !!file : mode === "link" ? !!url.trim() : !!existing
  return (
    <EditDialog
      title="Add document"
      description="Upload a file, store a link, or attach a document that already belongs to another asset (e.g. one invoice for several devices)."
      pending={save.isPending}
      submitLabel={mode === "existing" ? "Attach" : "Add document"}
      onSubmit={() => {
        if (ready) save.mutate(undefined)
      }}
      onClose={onClose}
    >
      <Tabs value={mode} onValueChange={(next) => setMode(next as Mode)}>
        <TabsList>
          <TabsTrigger value="upload">Upload</TabsTrigger>
          <TabsTrigger value="link">Link</TabsTrigger>
          <TabsTrigger value="existing">Existing</TabsTrigger>
        </TabsList>
        <TabsContent value="upload" className="space-y-4 pt-2">
          <div className="space-y-2">
            <Label htmlFor="document-file">File</Label>
            <Input
              id="document-file"
              type="file"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          </div>
          <DocumentFields
            idPrefix="document-upload"
            {...{ title, setTitle, type, setType, day, setDay }}
            titlePlaceholder={file?.name ?? "File name"}
          />
        </TabsContent>
        <TabsContent value="link" className="space-y-4 pt-2">
          <div className="space-y-2">
            <Label htmlFor="document-url">Link</Label>
            <Input
              id="document-url"
              type="url"
              value={url}
              maxLength={1024}
              placeholder="https://"
              onChange={(event) => setUrl(event.target.value)}
            />
          </div>
          <DocumentFields
            idPrefix="document-link"
            {...{ title, setTitle, type, setType, day, setDay }}
            titlePlaceholder="Link"
          />
        </TabsContent>
        <TabsContent value="existing" className="space-y-2 pt-2">
          <Label htmlFor="document-existing">Document</Label>
          <SearchableSelect
            id="document-existing"
            value={existing}
            onValueChange={setExisting}
            placeholder={library.isPending ? "Loading…" : "Choose a document…"}
            options={(library.data?.data ?? [])
              .filter((item) => !attachedIds.includes(item.id))
              .map((item) => ({
                value: item.id,
                label: item.title,
                description: [
                  item.document_type ? documentTypes[item.document_type] : null,
                  date(item.document_date),
                  `${item.link_count}× attached`,
                ]
                  .filter(Boolean)
                  .join(" · "),
                keywords: item.filename ? [item.filename] : [],
              }))}
            searchPlaceholder="Search documents…"
            emptyMessage="No other documents."
          />
        </TabsContent>
      </Tabs>
    </EditDialog>
  )
}

function EditDocumentDialog({
  document,
  onClose,
}: {
  document: DocumentPublic
  onClose: () => void
}) {
  const [title, setTitle] = useState(document.title)
  const [type, setType] = useState<DocumentType | "">(
    document.document_type ?? "",
  )
  const [day, setDay] = useState(document.document_date ?? "")
  const save = useAssetMutation(
    () =>
      AssetsService.updateDocument({
        path: { document_id: document.id },
        body: {
          title: title.trim(),
          document_type: type || null,
          document_date: day || null,
        },
      }),
    "Document saved",
    onClose,
  )
  return (
    <EditDialog
      title={`Edit ${document.title}`}
      description={
        document.link_count > 1
          ? `Attached to ${document.link_count} assets or models; changes apply everywhere.`
          : "Title, kind and date of the document."
      }
      pending={save.isPending}
      submitLabel="Save"
      onSubmit={() => {
        if (title.trim()) save.mutate(undefined)
      }}
      onClose={onClose}
    >
      <DocumentFields
        idPrefix="document-edit"
        {...{ title, setTitle, type, setType, day, setDay }}
      />
    </EditDialog>
  )
}

/**
 * Documents of an asset or model; assets also list their model's documents,
 * which are managed on the model.
 */
export function DocumentList({
  target,
  targetId,
  canWrite,
}: {
  target: AttachmentTarget
  targetId: string
  canWrite: boolean
}) {
  const confirm = useConfirm()
  const { showErrorToast } = useCustomToast()
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<DocumentPublic | null>(null)
  const documents = useQuery(
    assetsListTargetDocumentsOptions({ path: { target, target_id: targetId } }),
  )
  const download = useMutation({
    mutationFn: async (document: DocumentPublic) => {
      const response = await AssetsService.getDocumentContent({
        path: { document_id: document.id },
        responseType: "blob",
      })
      downloadBlob(
        response.data as unknown as Blob,
        document.filename ?? "file",
      )
    },
    onError: handleError.bind(showErrorToast),
  })
  const detach = useAssetMutation(
    (document: DocumentPublic) =>
      AssetsService.detachDocument({
        path: { target, target_id: targetId, document_id: document.id },
      }),
    "Document removed",
  )
  const data = documents.data?.data ?? []
  return (
    <div className="space-y-3">
      <QueryState
        pending={documents.isPending}
        error={documents.isError}
        loadingMessage="Loading documents…"
        errorMessage="Could not load documents."
        onRetry={() => void documents.refetch()}
      />
      {documents.data && data.length === 0 && (
        <p className="text-sm text-muted-foreground">No documents yet.</p>
      )}
      {data.length > 0 && (
        <ul className="divide-y rounded-md border">
          {data.map((document) => (
            <li
              key={`${document.id}-${document.inherited}`}
              className="flex items-center gap-3 p-2 text-sm"
            >
              {document.storage === "link" ? (
                <Link2 className="size-4 shrink-0 text-muted-foreground" />
              ) : (
                <FileText className="size-4 shrink-0 text-muted-foreground" />
              )}
              <div className="min-w-0 flex-1">
                {document.storage === "link" && document.url ? (
                  <a
                    href={document.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 font-medium underline-offset-4 hover:underline"
                  >
                    {document.title}
                    <ExternalLink className="size-3" aria-hidden="true" />
                  </a>
                ) : (
                  <button
                    type="button"
                    className="text-left font-medium underline-offset-4 hover:underline"
                    onClick={() => download.mutate(document)}
                  >
                    {document.title}
                  </button>
                )}
                <div className="text-xs text-muted-foreground">
                  {[
                    document.document_type
                      ? documentTypes[document.document_type]
                      : null,
                    date(document.document_date),
                    document.size_bytes != null
                      ? formatBytes(document.size_bytes)
                      : null,
                    document.link_count > 1
                      ? `attached ${document.link_count}×`
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
              {document.inherited && <Badge variant="secondary">model</Badge>}
              <RowActionsMenu
                label={`Actions for ${document.title}`}
                actions={[
                  {
                    label: "Download",
                    icon: <Download />,
                    onSelect: () => download.mutate(document),
                    hidden: document.storage !== "local",
                  },
                  {
                    label: "Edit",
                    icon: <Pencil />,
                    onSelect: () => setEditing(document),
                    hidden: !canWrite || document.inherited,
                  },
                  {
                    label: "Remove",
                    icon: <Unlink />,
                    destructive: true,
                    hidden: !canWrite || document.inherited,
                    onSelect: async () => {
                      if (
                        await confirm({
                          title: `Remove ${document.title}?`,
                          description:
                            document.link_count > 1
                              ? "It stays attached to the other assets or models."
                              : "It is attached nowhere else and will be deleted.",
                          confirmLabel: "Remove",
                          destructive: true,
                        })
                      )
                        detach.mutate(document)
                    },
                  },
                ]}
              />
            </li>
          ))}
        </ul>
      )}
      {canWrite && (
        <Button variant="outline" size="sm" onClick={() => setAdding(true)}>
          <FilePlus /> Add document
        </Button>
      )}
      {adding && (
        <AddDocumentDialog
          target={target}
          targetId={targetId}
          attachedIds={data
            .filter((item) => !item.inherited)
            .map((item) => item.id)}
          onClose={() => setAdding(false)}
        />
      )}
      {editing && (
        <EditDocumentDialog
          document={editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}
