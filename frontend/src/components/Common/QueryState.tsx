import { Button } from "@/components/ui/button"

// Render alongside cached content so a failed refresh never hides usable data.
export function QueryState({
  pending,
  error,
  loadingMessage,
  errorMessage,
  onRetry,
}: {
  pending: boolean
  error: boolean
  loadingMessage: string
  errorMessage: string
  onRetry?: () => void
}) {
  return (
    <>
      {pending && <p role="status">{loadingMessage}</p>}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage}
          {onRetry && (
            <>
              {" "}
              <Button variant="link" onClick={onRetry}>
                Retry
              </Button>
            </>
          )}
        </p>
      )}
    </>
  )
}
