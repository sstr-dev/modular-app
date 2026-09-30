const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const sockets = [], timers = new Map(), lifecycle = {};
let nextTimer = 0;
class Socket {
  constructor(url) { this.url = url; sockets.push(this); }
  send(data) { this.sent = JSON.parse(data); }
  close() { this.closed = true; this.onclose?.({code: 1000}); }
}
const window = {addEventListener: (name, handler) => { lifecycle[name] = handler; }};
vm.runInNewContext(fs.readFileSync('src/app/frontend/static/js/events.js', 'utf8'), {
  window, WebSocket: Socket, location: {protocol:'https:', host:'example.test'}, console,
  setTimeout: (fn, delay) => { timers.set(++nextTimer, {fn, delay}); return nextTimer; },
  clearTimeout: (id) => timers.delete(id),
});
const bus = window.appEvents;
assert.equal(sockets.length, 0);
const seen = [], states = [];
const off = bus.subscribe('task.changed', event => seen.push(event.task_id));
const offOther = bus.subscribe('notes.changed', () => assert.fail('Wrong topic'));
const offState = bus.onState(state => states.push(state));
assert.equal(sockets.length, 1);
assert.equal(sockets[0].url, 'wss://example.test/ws');
sockets[0].onopen();
assert.equal(sockets[0].sent.type, 'hello');
const data = JSON.stringify({version:1, type:'event', event:{name:'task.changed', task_id:'123'}});
sockets[0].onmessage({data:'invalid'});
sockets[0].onmessage({data:'null'});
sockets[0].onmessage({data});
assert.deepEqual(seen, ['123']);
sockets[0].onclose({code:1006});
assert.equal(timers.size, 1);
const [id, timer] = [...timers][0]; timers.delete(id); timer.fn();
assert.equal(sockets.length, 2);
sockets[0].onmessage({data});
assert.deepEqual(seen, ['123']);
lifecycle.pagehide();
assert.equal(sockets[1].closed, true);
assert.equal(timers.size, 0);
lifecycle.pageshow({persisted:true});
assert.equal(sockets.length, 3);
sockets[2].onopen();
sockets[2].onclose({code:1008});
assert.equal(bus.state, 'unauthorized');
assert.equal(timers.size, 0);
off(); offOther(); offState();
assert.equal(bus.state, 'disconnected');
assert.ok(states.includes('connected'));
assert.ok(states.includes('reconnecting'));
