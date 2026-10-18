import { zodResolver } from "@hookform/resolvers/zod"
import { useForm } from "react-hook-form"
import { z } from "zod"

import { Button } from "@/components/ui/button"
import { DialogFooter } from "@/components/ui/dialog"
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

const networkSchema = z.union([z.cidrv4(), z.cidrv6(), z.ipv4(), z.ipv6()])
const formSchema = z.object({
  name: z.string().trim().min(1, "Name is required"),
  role: z.enum(["read_only", "read_write"]),
  allowed_ips: z
    .string()
    .trim()
    .min(1, "At least one IP address or CIDR is required")
    .refine((value) => {
      const entries = value
        .split(",")
        .map((entry) => entry.trim())
        .filter(Boolean)
      return (
        entries.length > 0 &&
        entries.every((entry) => networkSchema.safeParse(entry).success)
      )
    }, "Enter valid IP addresses or CIDRs, separated by commas"),
})

export type ApiKeyFormData = z.infer<typeof formSchema>

interface ApiKeyFormProps {
  defaultValues?: ApiKeyFormData
  isPending: boolean
  onSubmit: (values: ApiKeyFormData) => void
  onCancel: () => void
}

export function ApiKeyForm({
  defaultValues,
  isPending,
  onSubmit,
  onCancel,
}: ApiKeyFormProps) {
  const form = useForm<ApiKeyFormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    defaultValues: defaultValues ?? {
      name: "",
      role: "read_write",
      allowed_ips: "0.0.0.0/0",
    },
  })

  return (
    <Form {...form}>
      <form onSubmit={form.handleSubmit(onSubmit)}>
        <fieldset disabled={isPending} className="grid gap-4 py-4">
          <FormField
            control={form.control}
            name="name"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Name</FormLabel>
                <FormControl>
                  <Input {...field} required autoComplete="off" />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="role"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Role</FormLabel>
                <Select
                  value={field.value}
                  onValueChange={field.onChange}
                  disabled={isPending}
                >
                  <FormControl>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                  </FormControl>
                  <SelectContent>
                    <SelectItem value="read_only">Read-only</SelectItem>
                    <SelectItem value="read_write">Read-write</SelectItem>
                  </SelectContent>
                </Select>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="allowed_ips"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Allowed IPs</FormLabel>
                <FormControl>
                  <Input
                    {...field}
                    required
                    autoComplete="off"
                    spellCheck={false}
                  />
                </FormControl>
                <FormDescription>
                  Comma-separated IP addresses or CIDRs. Use 0.0.0.0/0 to allow
                  all.
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
        </fieldset>
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={isPending}
          >
            Cancel
          </Button>
          <LoadingButton
            type="submit"
            loading={isPending}
            disabled={!!defaultValues && !form.formState.isDirty}
          >
            {defaultValues ? "Save" : "Create"}
          </LoadingButton>
        </DialogFooter>
      </form>
    </Form>
  )
}
