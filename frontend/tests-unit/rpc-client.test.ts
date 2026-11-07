import { afterEach, expect, test } from "bun:test"
import { RpcClient, RpcError } from "../src/lib/rpc"

class Socket {
  static OPEN = 1
  static instances: Socket[] = []
  readyState = 0
  sent: { id: number; method: string; params: Record<string, unknown> }[] = []
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: (event: { code: number }) => void
  onerror?: () => void
  constructor(public url: string) {
    Socket.instances.push(this)
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  send(value: string) {
    this.sent.push(JSON.parse(value))
  }
  message(value: unknown) {
    this.onmessage?.({ data: JSON.stringify(value) })
  }
  answer(id: number, result: unknown) {
    this.message({ jsonrpc: "2.0", id, result })
  }
  close(code = 1000) {
    if (code !== 1000 && (code < 3000 || code > 4999))
      throw new DOMException("Invalid close code", "InvalidAccessError")
    this.disconnect(code)
  }
  disconnect(code: number) {
    if (this.readyState === 3) return
    this.readyState = 3
    this.onclose?.({ code })
  }
}
const original = globalThis.WebSocket
const clients: RpcClient[] = []
function client() {
  globalThis.WebSocket = Socket as unknown as typeof WebSocket
  Socket.instances = []
  const rpc = new RpcClient("ws://localhost/rpc/ws", () => "private-token")
  clients.push(rpc)
  return rpc
}
const flush = () => new Promise((resolve) => setTimeout(resolve, 0))
async function login(socket: Socket) {
  socket.open()
  expect(socket.url).not.toContain("private-token")
  const auth = socket.sent[0]
  expect(auth.method).toBe("auth.login")
  socket.answer(auth.id, { version: 1 })
  await flush()
}
afterEach(() => {
  for (const rpc of clients.splice(0)) rpc.close()
  globalThis.WebSocket = original
})

test("correlates out-of-order RPC results and structured errors", async () => {
  const rpc = client()
  const first = rpc.call("printers.list")
  const socket = Socket.instances[0]
  await login(socket)
  const second = rpc.call("system.ping")
  await flush()
  const a = socket.sent.find((item) => item.method === "printers.list")!
  const b = socket.sent.find((item) => item.method === "system.ping")!
  socket.answer(b.id, { pong: true })
  socket.answer(a.id, { data: [] })
  expect(await first).toEqual({ data: [] })
  expect(await second).toEqual({ pong: true })
  const denied = rpc.call("printers.start").catch((error) => error)
  await flush()
  socket.message({
    jsonrpc: "2.0",
    id: socket.sent.at(-1)!.id,
    error: { code: -32003, message: "Permission denied" },
  })
  expect(await denied).toBeInstanceOf(RpcError)
})

test("reconnect restores subscriptions but never replays commands", async () => {
  const rpc = client()
  const values: unknown[] = []
  const states: boolean[] = []
  const dispose = rpc.subscribe(
    "printers.subscribe",
    { limit: 24 },
    (value) => values.push(value),
    (state) => states.push(state),
  )
  const socket = Socket.instances[0]
  await login(socket)
  socket.answer(socket.sent.at(-1)!.id, { subscription: "old" })
  await flush()
  socket.message({
    jsonrpc: "2.0",
    method: "printers.changed",
    params: { subscription: "old", type: "snapshot", data: [] },
  })
  expect(values.length).toBe(1)
  const command = rpc.call("printers.start").catch((error) => error)
  await flush()
  socket.disconnect(1006)
  expect((await command).message).toContain("outcome is unknown")
  const deadline = Date.now() + 3000
  while (Socket.instances.length < 2 && Date.now() < deadline)
    await new Promise((resolve) => setTimeout(resolve, 25))
  expect(Socket.instances.length).toBe(2)
  const replacement = Socket.instances[1]
  await login(replacement)
  expect(replacement.sent.map((item) => item.method)).toEqual([
    "auth.login",
    "printers.subscribe",
  ])
  replacement.answer(replacement.sent.at(-1)!.id, { subscription: "new" })
  await flush()
  replacement.message({
    jsonrpc: "2.0",
    method: "printers.changed",
    params: { subscription: "new", type: "snapshot", data: [] },
  })
  expect(values.length).toBe(2)
  expect(states.at(-1)).toBe(true)
  dispose()
  expect(replacement.sent.at(-1)!.method).toBe("subscriptions.unsubscribe")
  replacement.answer(replacement.sent.at(-1)!.id, { removed: true })
  await flush()
})

test.each([-32001, -32003])(
  "subscription failure closes with a browser-valid code (%s)",
  async (code) => {
    const rpc = client()
    const states: boolean[] = []
    rpc.subscribe(
      "printers.subscribe",
      {},
      () => {},
      (ready) => states.push(ready),
    )
    const socket = Socket.instances[0]
    await login(socket)
    socket.message({
      jsonrpc: "2.0",
      id: socket.sent.at(-1)!.id,
      error: { code, message: "Subscription rejected" },
    })
    await flush()
    expect(socket.readyState).toBe(3)
    expect(states.at(-1)).toBe(false)
    if (code === -32001) {
      await new Promise((resolve) => setTimeout(resolve, 1600))
      expect(Socket.instances.length).toBe(1)
    }
  },
)
