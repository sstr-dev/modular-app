/** Shared JSON-RPC transport. Only subscriptions are restored after reconnects. */
export class RpcError extends Error {
  constructor(
    public code: number,
    message: string,
  ) {
    super(message)
  }
}

type Pending = {
  resolve: (value: unknown) => void
  reject: (error: Error) => void
  timer: ReturnType<typeof setTimeout>
}
type Subscription = {
  method: string
  params: Record<string, unknown>
  id?: string
  active: boolean
  data: (value: unknown) => void
  state: (ready: boolean) => void
}

export class RpcClient {
  private socket?: WebSocket
  private pending = new Map<number, Pending>()
  private subscriptions = new Set<Subscription>()
  private sequence = 0
  private ready = false
  private stopped = false
  private connecting?: Promise<void>
  private retry?: ReturnType<typeof setTimeout>
  private ping?: ReturnType<typeof setInterval>
  private delay = 1000

  constructor(
    private url: string,
    private token: () => string | null,
  ) {}

  private connect(): Promise<void> {
    if (this.ready) return Promise.resolve()
    if (this.connecting) return this.connecting
    this.stopped = false
    const credential = this.token()
    if (!credential)
      return Promise.reject(new RpcError(-32001, "Authentication required"))
    const socket = new WebSocket(this.url)
    this.socket = socket
    this.connecting = new Promise<void>((resolve, reject) => {
      const opening = setTimeout(() => socket.close(), 10000)
      socket.onopen = () => {
        void this.request<{ version: number }>("auth.login", {
          token: credential,
        })
          .then((result) => {
            if (result.version !== 1)
              throw new RpcError(-32001, "Unsupported RPC version")
            if (this.socket !== socket || socket.readyState !== WebSocket.OPEN)
              return
            clearTimeout(opening)
            this.ready = true
            this.delay = 1000
            this.ping = setInterval(() => {
              if (this.token() !== credential) {
                // Refreshed token: reconnect with it; logged out: stop.
                socket.close(this.token() ? 4002 : 4001)
                return
              }
              void this.request("system.ping", {}).catch(() => socket.close())
            }, 15000)
            for (const subscription of this.subscriptions)
              this.restore(subscription)
            resolve()
          })
          .catch((error) => {
            reject(error)
            socket.close(
              error instanceof RpcError && error.code === -32001 ? 4001 : 4011,
            )
          })
      }
      socket.onmessage = (event) => {
        if (socket !== this.socket) return
        try {
          const message = JSON.parse(event.data)
          if (message.jsonrpc !== "2.0") throw new Error("Invalid RPC response")
          if ("id" in message) {
            const pending = this.pending.get(message.id)
            if (!pending) return
            this.pending.delete(message.id)
            clearTimeout(pending.timer)
            if (message.error)
              pending.reject(
                new RpcError(message.error.code, message.error.message),
              )
            else if ("result" in message) pending.resolve(message.result)
            else {
              pending.reject(new Error("Missing RPC result"))
              socket.close()
            }
          } else if (message.params?.subscription) {
            for (const subscription of this.subscriptions) {
              if (subscription.id !== message.params.subscription) continue
              if (message.method === "subscriptions.error") {
                subscription.state(false)
                socket.close(
                  message.params.error?.code === -32001 ? 4001 : 4011,
                )
              } else {
                subscription.data(message.params)
                subscription.state(true)
              }
            }
          }
        } catch {
          socket.close()
        }
      }
      socket.onerror = () => socket.close()
      socket.onclose = (event) => {
        clearTimeout(opening)
        if (socket !== this.socket) return
        clearInterval(this.ping)
        this.ready = false
        this.connecting = undefined
        const error = new Error(
          "RPC connection lost; pending call outcome is unknown",
        )
        reject(error)
        for (const pending of this.pending.values()) {
          clearTimeout(pending.timer)
          pending.reject(error)
        }
        this.pending.clear()
        for (const subscription of this.subscriptions) {
          subscription.id = undefined
          subscription.state(false)
        }
        if (
          !this.stopped &&
          this.subscriptions.size &&
          event.code !== 1008 &&
          event.code !== 4001
        ) {
          this.retry = setTimeout(
            () => {
              void this.connect().catch(() => {})
            },
            this.delay + Math.random() * 500,
          )
          this.delay = Math.min(this.delay * 2, 30000)
        }
      }
    })
    return this.connecting
  }

  private request<T>(
    method: string,
    params: Record<string, unknown>,
  ): Promise<T> {
    if (this.socket?.readyState !== WebSocket.OPEN)
      return Promise.reject(new Error("RPC disconnected"))
    if (this.pending.size >= 64)
      return Promise.reject(new Error("Too many pending RPC calls"))
    const id = ++this.sequence
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(new Error("RPC timeout; call outcome is unknown"))
      }, 10000)
      this.pending.set(id, {
        resolve: (value) => resolve(value as T),
        reject,
        timer,
      })
      try {
        this.socket?.send(
          JSON.stringify({ jsonrpc: "2.0", id, method, params }),
        )
      } catch (error) {
        clearTimeout(timer)
        this.pending.delete(id)
        reject(error)
      }
    })
  }

  async call<T>(
    method: string,
    params: Record<string, unknown> = {},
  ): Promise<T> {
    await this.connect()
    return this.request<T>(method, params)
  }

  private restore(subscription: Subscription) {
    void this.request<{ subscription: string }>(
      subscription.method,
      subscription.params,
    )
      .then((result) => {
        if (typeof result.subscription !== "string")
          throw new Error("Invalid subscription result")
        if (!subscription.active) {
          void this.request("subscriptions.unsubscribe", result).catch(() => {})
          return
        }
        subscription.id = result.subscription
      })
      .catch((error) => {
        if (!subscription.active) return
        subscription.state(false)
        this.socket?.close(
          error instanceof RpcError && error.code === -32001 ? 4001 : 4011,
        )
      })
  }

  subscribe(
    method: string,
    params: Record<string, unknown>,
    data: (value: unknown) => void,
    state: (ready: boolean) => void,
  ) {
    const subscription: Subscription = {
      method,
      params,
      data,
      state,
      active: true,
    }
    this.subscriptions.add(subscription)
    state(false)
    if (this.ready) this.restore(subscription)
    else void this.connect().catch(() => {})
    return () => {
      subscription.active = false
      this.subscriptions.delete(subscription)
      if (subscription.id && this.ready)
        void this.request("subscriptions.unsubscribe", {
          subscription: subscription.id,
        }).catch(() => {})
    }
  }

  close() {
    this.stopped = true
    clearTimeout(this.retry)
    clearInterval(this.ping)
    this.socket?.close()
  }
}

let shared: { owner: string; client: RpcClient } | undefined

/** Close the shared connection (session ended). */
export function closeRpcClient() {
  shared?.client.close()
  shared = undefined
}
export function getRpcClient(owner: string) {
  if (shared?.owner === owner) return shared.client
  shared?.client.close()
  const base = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "")
  const url = new URL(`${base}/api/v1/rpc/ws`, window.location.origin)
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
  const client = new RpcClient(url.toString(), () =>
    localStorage.getItem("access_token"),
  )
  shared = { owner, client }
  return client
}
