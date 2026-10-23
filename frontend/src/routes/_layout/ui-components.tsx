/** biome-ignore-all assist/source/organizeImports: <explanation> */
import { createFileRoute, redirect } from "@tanstack/react-router"
import { ChevronDown, Mail, Search } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { UsersService } from "@/client"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ButtonGroup } from "@/components/ui/button-group"
import {
  Breadcrumb,
  BreadcrumbList,
  BreadcrumbItem,
  BreadcrumbSeparator,
  BreadcrumbLink,
  BreadcrumbPage,
} from "@/components/ui/breadcrumb"

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
  FieldTitle,
} from "@/components/ui/field"

import { Switch } from "@/components/ui/switch"

import { Input } from "@/components/ui/input"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
  InputGroupText,
  InputGroupTextarea,
} from "@/components/ui/input-group"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { PasswordInput } from "@/components/ui/password-input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Textarea } from "@/components/ui/textarea"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

export const Route = createFileRoute("/_layout/ui-components")({
  staticData: { breadcrumb: "UI Components" },
  component: UiComponents,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [
      { title: `UI Components - ${import.meta.env.VITE_BRAND_NAME || "Apps"}` },
    ],
  }),
})

function UiComponents() {
  const [disabled, setDisabled] = useState(false)
  const [loading, setLoading] = useState(false)
  const [email, setEmail] = useState("")
  const [error, setError] = useState("")
  const [submitted, setSubmitted] = useState(false)
  const [selection, setSelection] = useState("comfortable")

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <h1 data-page-title className="text-xl font-semibold tracking-tight">
          UI Components
        </h1>
        <p data-page-description className="text-sm text-muted-foreground">
          Try inputs, states and interactions. Demo values stay on this page.
        </p>
      </header>
      <div className="flex flex-wrap items-center gap-6 rounded-lg border p-4">
        <div className="flex items-center gap-2">
          <Checkbox
            id="demo-disabled"
            checked={disabled}
            onCheckedChange={(value) => setDisabled(value === true)}
          />
          <Label htmlFor="demo-disabled">Disable input examples</Label>
        </div>
        <div className="flex items-center gap-2">
          <Checkbox
            id="demo-loading"
            checked={loading}
            onCheckedChange={(value) => setLoading(value === true)}
          />
          <Label htmlFor="demo-loading">Show loading state</Label>
        </div>
      </div>
      <div className="grid min-w-0 gap-6 xl:grid-cols-2">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Buttons</CardTitle>
            <CardDescription>
              Variants, grouped actions and loading feedback.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap gap-2">
              {(
                [
                  "default",
                  "secondary",
                  "outline",
                  "ghost",
                  "destructive",
                  "link",
                ] as const
              ).map((variant) => (
                <Button
                  key={variant}
                  variant={variant}
                  disabled={disabled}
                  onClick={() => toast(`Clicked ${variant}`)}
                >
                  {variant}
                </Button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <ButtonGroup>
                <Button
                  variant="outline"
                  disabled={disabled}
                  onClick={() => toast("Previous selected")}
                >
                  Previous
                </Button>
                <Button
                  variant="outline"
                  disabled={disabled}
                  onClick={() => toast("Next selected")}
                >
                  Next
                </Button>
              </ButtonGroup>
              <LoadingButton
                loading={loading}
                disabled={disabled}
                onClick={() => toast.success("Demo action completed")}
              >
                Save demo
              </LoadingButton>
              <Button disabled>Disabled</Button>
            </div>
          </CardContent>
        </Card>
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Input, Textarea & Field</CardTitle>
            <CardDescription>
              Submit an empty or invalid email to test validation.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form
              noValidate
              onSubmit={(event) => {
                event.preventDefault()
                const valid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)
                setError(valid ? "" : "Enter a valid email address.")
                setSubmitted(valid)
              }}
            >
              <FieldSet disabled={disabled}>
                <FieldGroup>
                  <Field data-invalid={!!error}>
                    <FieldLabel htmlFor="demo-email">Email</FieldLabel>
                    <Input
                      id="demo-email"
                      type="email"
                      value={email}
                      onChange={(event) => {
                        setEmail(event.target.value)
                        setError("")
                        setSubmitted(false)
                      }}
                      placeholder="you@example.com"
                      aria-invalid={!!error}
                      aria-describedby={
                        error ? "demo-email-error" : "demo-email-help"
                      }
                    />
                    <FieldDescription id="demo-email-help">
                      A sample address for this preview.
                    </FieldDescription>
                    {error && (
                      <FieldError id="demo-email-error">{error}</FieldError>
                    )}
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="demo-password">Password</FieldLabel>
                    <PasswordInput
                      id="demo-password"
                      placeholder="Try show / hide"
                      autoComplete="new-password"
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="demo-notes">Notes</FieldLabel>
                    <Textarea
                      id="demo-notes"
                      placeholder="Write a few lines…"
                      rows={3}
                    />
                  </Field>
                  <Button type="submit">Validate demo</Button>
                  {submitted && (
                    <p role="status" className="text-sm text-muted-foreground">
                      Valid input. Nothing was saved.
                    </p>
                  )}
                </FieldGroup>
              </FieldSet>
            </form>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>FieldSet</CardTitle>
            <CardDescription>FieldSet</CardDescription>
          </CardHeader>
          <CardContent>
            <FieldSet>
              <FieldLegend>Profile</FieldLegend>
              <FieldDescription>
                This appears on invoices and emails.
              </FieldDescription>
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="name">Full name</FieldLabel>
                  <Input
                    id="name"
                    autoComplete="off"
                    placeholder="Evil Rabbit"
                  />
                  <FieldDescription>
                    This appears on invoices and emails.
                  </FieldDescription>
                </Field>
                <Field>
                  <FieldLabel htmlFor="username">Username</FieldLabel>
                  <Input id="username" autoComplete="off" aria-invalid />
                  <FieldError>Choose another username.</FieldError>
                </Field>
                <Field orientation="horizontal">
                  <Switch id="newsletter" />
                  <FieldLabel htmlFor="newsletter">
                    Subscribe to the newsletter
                  </FieldLabel>
                </Field>

                <FieldLabel htmlFor="switch-share">
                  <Field orientation="horizontal">
                    <FieldContent>
                      <FieldTitle>Share across devices</FieldTitle>
                      <FieldDescription>
                        Focus is shared across devices, and turns off when you
                        leave the app.
                      </FieldDescription>
                    </FieldContent>
                    <Switch id="switch-share" />
                  </Field>
                </FieldLabel>
                <FieldLabel htmlFor="switch-notifications">
                  <Field orientation="horizontal">
                    <FieldContent>
                      <FieldTitle>Enable notifications</FieldTitle>
                      <FieldDescription>
                        Receive notifications when focus mode is enabled or
                        disabled.
                      </FieldDescription>
                    </FieldContent>
                    <Switch id="switch-notifications" defaultChecked />
                  </Field>
                </FieldLabel>
              </FieldGroup>
            </FieldSet>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Input Group</CardTitle>
            <CardDescription>
              Icons, text addons and inline actions.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <fieldset disabled={disabled} className="space-y-4">
              <Field>
                <FieldLabel htmlFor="demo-search">Search</FieldLabel>
                <InputGroup>
                  <InputGroupAddon>
                    <Search aria-hidden="true" />
                  </InputGroupAddon>
                  <InputGroupInput
                    id="demo-search"
                    placeholder="Search components…"
                  />
                  <InputGroupAddon align="inline-end">
                    <InputGroupButton
                      onClick={() => toast("Demo search completed")}
                    >
                      Search
                    </InputGroupButton>
                  </InputGroupAddon>
                </InputGroup>
              </Field>
              <Field>
                <FieldLabel htmlFor="demo-website">Website</FieldLabel>
                <InputGroup>
                  <InputGroupAddon>
                    <InputGroupText>https://</InputGroupText>
                  </InputGroupAddon>
                  <InputGroupInput
                    id="demo-website"
                    placeholder="example.com"
                  />
                </InputGroup>
              </Field>
              <Field>
                <FieldLabel htmlFor="demo-message">Message</FieldLabel>
                <InputGroup>
                  <InputGroupTextarea
                    id="demo-message"
                    placeholder="Write a message…"
                  />
                  <InputGroupAddon align="block-end">
                    <InputGroupText>
                      <Mail aria-hidden="true" />
                      Draft
                    </InputGroupText>
                    <InputGroupButton
                      className="ml-auto"
                      onClick={() => toast.success("Demo message previewed")}
                    >
                      Preview
                    </InputGroupButton>
                  </InputGroupAddon>
                </InputGroup>
              </Field>
            </fieldset>
          </CardContent>
        </Card>
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Selection & Navigation</CardTitle>
            <CardDescription>
              Select menus, tabs and collapsible content.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <Field>
              <FieldLabel htmlFor="demo-density">Density</FieldLabel>
              <Select
                value={selection}
                onValueChange={setSelection}
                disabled={disabled}
              >
                <SelectTrigger id="demo-density" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="compact">Compact</SelectItem>
                  <SelectItem value="comfortable">Comfortable</SelectItem>
                  <SelectItem value="spacious">Spacious</SelectItem>
                </SelectContent>
              </Select>
              <FieldDescription>Selected: {selection}</FieldDescription>
            </Field>
            <Tabs defaultValue="preview">
              <TabsList aria-label="Demo views">
                <TabsTrigger value="preview">Preview</TabsTrigger>
                <TabsTrigger value="details">Details</TabsTrigger>
              </TabsList>
              <TabsContent value="preview">Preview tab content.</TabsContent>
              <TabsContent value="details">Details tab content.</TabsContent>
            </Tabs>
            <Collapsible className="rounded-md border p-3">
              <CollapsibleTrigger asChild>
                <Button
                  variant="ghost"
                  className="group w-full justify-between"
                >
                  Toggle details
                  <ChevronDown className="transition-transform group-data-[state=open]:rotate-180" />
                </Button>
              </CollapsibleTrigger>
              <CollapsibleContent className="px-3 pt-3 text-sm text-muted-foreground">
                This section opens and closes with the Collapsible component.
              </CollapsibleContent>
            </Collapsible>
          </CardContent>
        </Card>
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Overlays & Feedback</CardTitle>
            <CardDescription>
              Open each component and try keyboard navigation.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Dialog>
              <DialogTrigger asChild>
                <Button variant="outline">Open dialog</Button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Demo dialog</DialogTitle>
                  <DialogDescription>
                    Close using the close button or Escape.
                  </DialogDescription>
                </DialogHeader>
                <p>This dialog contains sample content.</p>
              </DialogContent>
            </Dialog>
            <Sheet>
              <SheetTrigger asChild>
                <Button variant="outline">Open sheet</Button>
              </SheetTrigger>
              <SheetContent>
                <SheetHeader>
                  <SheetTitle>Demo sheet</SheetTitle>
                  <SheetDescription>
                    A panel for supplementary content.
                  </SheetDescription>
                </SheetHeader>
                <p className="px-4">Try closing with Escape.</p>
              </SheetContent>
            </Sheet>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline">
                  Open menu
                  <ChevronDown />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuItem
                  onSelect={() => toast("First action selected")}
                >
                  First action
                </DropdownMenuItem>
                <DropdownMenuItem
                  onSelect={() => toast("Second action selected")}
                >
                  Second action
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="outline">Hover or focus</Button>
              </TooltipTrigger>
              <TooltipContent>Demo tooltip</TooltipContent>
            </Tooltip>
            <Button onClick={() => toast.success("Success notification")}>
              Success toast
            </Button>
            <Button
              variant="destructive"
              onClick={() => toast.error("Demo error notification")}
            >
              Error toast
            </Button>
          </CardContent>
        </Card>
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Display</CardTitle>
            <CardDescription>
              Badges, avatars, alerts, skeletons and tables.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <Avatar>
                <AvatarFallback>UI</AvatarFallback>
              </Avatar>
              {(
                ["default", "secondary", "outline", "destructive"] as const
              ).map((variant) => (
                <Badge key={variant} variant={variant}>
                  {variant}
                </Badge>
              ))}
            </div>
            <Separator />
            <Alert>
              <AlertTitle>Preview mode</AlertTitle>
              <AlertDescription>
                All examples use local demo data.
              </AlertDescription>
            </Alert>
            <div
              className="flex items-center gap-3"
              role="status"
              aria-label="Loading preview"
            >
              <Skeleton className="size-10 rounded-full" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Component</TableHead>
                  <TableHead>State</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow>
                  <TableCell>Input</TableCell>
                  <TableCell>{disabled ? "Disabled" : "Ready"}</TableCell>
                </TableRow>
                <TableRow>
                  <TableCell>Loading button</TableCell>
                  <TableCell>{loading ? "Loading" : "Ready"}</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Others</CardTitle>
            <CardDescription>Breadcrumb, ...</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <Breadcrumb>
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="/">Home</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbLink href="/components">Components</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbPage>Breadcrumb</BreadcrumbPage>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
