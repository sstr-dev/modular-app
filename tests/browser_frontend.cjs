"use strict";
// Real Chromium and HTTP/WebSocket traffic, using temporary data and no npm packages.
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const directory = fs.mkdtempSync(path.join(os.tmpdir(), "modular-browser-"));
let server, browser;
const errors = [];
async function main() {
  server = spawn(path.join(root, ".venv/bin/python"), ["tests/frontend_server.py", directory], {cwd:root, stdio:["ignore", "pipe", "inherit"]});
  const info = await new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error("Server startup timed out")), 15000);
    server.stdout.on("data", (chunk) => {
      output += chunk;
      if (output.includes("\n")) { clearTimeout(timeout); resolve(JSON.parse(output.split("\n")[0])); }
    });
    server.once("error", reject);
    server.once("exit", (code) => { if (code) reject(new Error(`Server exited ${code}`)); });
  });
  const origin = `http://127.0.0.1:${info.port}`;
  for (let i=0; i<100; i++) {
    try { if ((await fetch(`${origin}/health`)).ok) break; } catch {}
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  browser = spawn("chromium", ["--headless", "--no-sandbox", "--disable-gpu", "--disable-background-networking", "--no-first-run", "--no-default-browser-check", "--remote-debugging-pipe", `--user-data-dir=${path.join(directory, "chromium")}`, "about:blank"], {stdio:["ignore","ignore","ignore","pipe","pipe"]});
  let sequence = 0, buffer = "";
  const pending = new Map();
  browser.stdio[4].on("data", (chunk) => {
    buffer += chunk;
    let end;
    while ((end=buffer.indexOf("\0")) !== -1) {
      const message = JSON.parse(buffer.slice(0,end)); buffer=buffer.slice(end+1);
      if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
      const callback = pending.get(message.id);
      if (callback) { pending.delete(message.id); callback(message); }
    }
  });
  const command = (method, params={}, sessionId) => new Promise((resolve,reject) => {
    const id=++sequence;
    const timeout=setTimeout(() => { pending.delete(id); reject(new Error(`CDP timeout: ${method}`)); },15000);
    pending.set(id,(message) => { clearTimeout(timeout); message.error ? reject(new Error(JSON.stringify(message.error))) : resolve(message.result); });
    browser.stdio[3].write(JSON.stringify({id,method,params,sessionId})+"\0");
  });
  const {targetId}=await command("Target.createTarget",{url:"about:blank"});
  const {sessionId}=await command("Target.attachToTarget",{targetId,flatten:true});
  await command("Runtime.enable",{},sessionId);
  const evaluate=async (expression) => {
    const result=await command("Runtime.evaluate",{expression,awaitPromise:true,returnByValue:true},sessionId);
    if(result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
    return result.result.value;
  };
  const wait=async(expression) => {
    for(let i=0;i<120;i++) {
      try { if(await evaluate(`Boolean(${expression})`)) return; } catch {}
      await new Promise(resolve=>setTimeout(resolve,100));
    }
    const diagnostic = await evaluate(`JSON.stringify({url:location.href,state:document.readyState,rpc:document.getElementById("message-log")?.textContent.slice(-1800),frame:[...document.querySelectorAll('iframe')].map(f=>({src:f.src,state:f.contentDocument?.readyState,text:f.contentDocument?.body?.textContent.slice(0,400)}))})`);
    throw new Error(`Browser condition timed out: ${expression}\n${diagnostic}\n${errors.join("\n")}`);
  };
  const navigate=async(route, condition) => {
    await command("Page.navigate",{url:origin+route},sessionId);
    await wait(`location.pathname === ${JSON.stringify(route.split("?")[0])} && document.readyState === 'complete' && (${condition})`);
  };
  await navigate("/", "document.getElementById('api-status')?.textContent.includes('API available')");
  const systemTheme = async (value) => command("Emulation.setEmulatedMedia", {features:[{name:"prefers-color-scheme",value}]},sessionId);
  const chooseTheme = async (value) => evaluate(`document.getElementById('theme-switcher').value=${JSON.stringify(value)};document.getElementById('theme-switcher').dispatchEvent(new Event('change'))`);
  await systemTheme('light');
  await wait(`document.documentElement.dataset.theme==='white'`);
  assert.equal(await evaluate(`getComputedStyle(document.body).backgroundColor`),'rgb(255, 255, 255)');
  await systemTheme('dark');
  await wait(`document.documentElement.dataset.theme==='dark'`);
  await chooseTheme('white');
  await navigate('/tasks/history', "document.getElementById('theme-switcher')?.value==='white'");
  assert.equal(await evaluate(`document.documentElement.dataset.theme`),'white');
  await chooseTheme('dark'); await systemTheme('light');
  assert.equal(await evaluate(`document.documentElement.dataset.theme`),'dark');
  await chooseTheme('auto');
  await wait(`document.documentElement.dataset.theme==='white'`);
  await navigate('/', "document.getElementById('dashboard-updated')?.textContent.includes('Last checked')");
  assert.ok(await evaluate(`document.getElementById('dashboard-apps').textContent.includes('Alpha')`));
  console.log('PASS theme system changes, explicit selection and persistence');
  await navigate("/tasks/examples", "document.getElementById('add-form')");
  await evaluate(`document.getElementById('add-form').requestSubmit()`);
  await wait(`document.getElementById('feedback').textContent.includes('accepted')`);
  await navigate("/tasks/history", "document.querySelector('#task-list tr') && document.getElementById('ws-status').textContent.includes('connected')");
  assert.match(await evaluate(`document.getElementById('task-list').textContent`), /SUCCESS/);
  assert.match(await evaluate(`document.getElementById('task-list').textContent`), /5/);
  await evaluate(`document.getElementById('status-filter').value='FAILURE';document.getElementById('status-filter').dispatchEvent(new Event('change'))`);
  await wait(`document.getElementById('empty-state').textContent.includes('No tasks') && !document.getElementById('empty-state').hidden`);
  console.log("PASS task submission, history, filtering and live WebSocket connection");

  for (const width of [1440,390]) {
    await command("Emulation.setDeviceMetricsOverride",{width,height:900,deviceScaleFactor:1,mobile:false},sessionId);
    await evaluate(`document.querySelector('[data-navbar-dropdown]').open=true`);
    await wait(`document.querySelector('.navbar-dropdown').getBoundingClientRect().height > 0`);
    await new Promise(resolve=>setTimeout(resolve,100));
    const rect=await evaluate(`(() => {const d=document.querySelector('[data-navbar-dropdown]'); const p=d.querySelector('ul').getBoundingClientRect(),s=d.querySelector('summary').getBoundingClientRect();return {left:p.left,right:p.right,top:p.top,bottom:s.bottom,width:innerWidth,overflow:document.documentElement.scrollWidth};})()`);
    assert.ok(rect.left>=0 && rect.right<=rect.width && Math.abs(rect.top-rect.bottom)<3,JSON.stringify(rect));
    assert.ok(rect.overflow<=width,JSON.stringify(rect));
  }
  console.log("PASS desktop/mobile dropdown positioning");
  await command("Emulation.setDeviceMetricsOverride",{width:1440,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  await navigate("/settings/menu", "document.getElementById('editor-status')?.textContent.includes('custom links')");
  await evaluate(`(() => {const f=document.getElementById('menu-form');f.elements.title.value='Browser icon';f.elements.url.value='/docs';f.elements.icon.value='⚙';f.elements.icon_only.checked=true;f.requestSubmit();})()`);
  await wait(`document.querySelector('a[aria-label="Browser icon"]')`);
  assert.equal(await evaluate(`document.querySelector('a[aria-label="Browser icon"]').textContent.trim()`),"⚙");
  await evaluate(`window.applicationEditor.open();(() => {const f=document.getElementById('application-form');f.elements.id.value='service';f.elements.name.value='Managed service';f.elements.method.value='link';f.elements.method.dispatchEvent(new Event('change'));f.elements.url.value='https://first.test/';f.requestSubmit();})()`);
  await wait(`document.getElementById('application-status').textContent.includes('saved in the database') && document.getElementById('menu-form').elements.application_id.value==='service'`);
  await evaluate(`document.getElementById('menu-form').elements.title.value='Managed service';document.getElementById('menu-form').requestSubmit()`);
  await wait(`document.querySelector('a[aria-label="Managed service"]') || document.querySelector('nav').textContent.includes('Managed service')`);
  assert.equal((await (await fetch(origin+'/api/v1/menu')).json()).find(item=>item.title==='Managed service').application_id, 'service');
  console.log("PASS shared application form and database-linked menu entry");
  await navigate("/tools/docs", "document.querySelector('iframe')?.contentDocument?.getElementById('swagger-ui')");
  assert.ok(await evaluate(`!!document.querySelector('nav[aria-label="Main menu"]')`));
  for (const width of [1440, 390]) {
    await command("Emulation.setDeviceMetricsOverride", {width,height:900,deviceScaleFactor:1,mobile:false},sessionId);
    const geometry = await evaluate(`(() => {const f=document.querySelector('iframe').getBoundingClientRect();const h=document.querySelector('header').getBoundingClientRect();const a=document.querySelector('nav a[aria-label="Open in new tab"]');return {left:f.left,right:f.right,top:f.top,bottom:f.bottom,header:h.bottom,width:innerWidth,height:innerHeight,external:a?.getAttribute('href'),overflow:document.documentElement.scrollHeight};})()`);
    assert.ok(Math.abs(geometry.top-geometry.header)<1 && Math.abs(geometry.bottom-geometry.height)<1,JSON.stringify(geometry));
    assert.equal(geometry.left,0); assert.equal(geometry.right,width);
    assert.equal(geometry.external,'/docs'); assert.ok(geometry.overflow<=900);
  }
  await command("Emulation.setDeviceMetricsOverride", {width:1440,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  console.log("PASS full-viewport embedded page and navbar new-tab action on desktop/mobile");
  await navigate("/tools/flask", "document.querySelector('iframe')?.contentDocument?.body.textContent.includes('Task')");
  console.log("PASS menu editor, icon-only entry, docs and Flask frames");

  await navigate("/tools/websocket", "document.getElementById('connect')");
  await evaluate(`document.getElementById('connect').click()`);
  await wait(`document.getElementById('modules').textContent.includes('tasks')`);
  await evaluate(`document.getElementById('method').value='tasks.add';document.getElementById('params').value=JSON.stringify({payload:{a:4,b:6}});document.getElementById('rpc-form').requestSubmit()`);
  await wait(`document.getElementById('message-log').textContent.includes('"sum": 10')`);
  console.log("PASS WebSocket discovery and task execution");

  await navigate("/settings/menu?application=service", "document.getElementById('application-editor')?.open && document.getElementById('application-form').elements.id.value==='service'");
  assert.equal(await evaluate(`document.getElementById('save-link').textContent`), 'Save changes');
  await evaluate(`document.getElementById('application-form').elements.url.value='https://changed.test/';document.getElementById('application-form').requestSubmit()`);
  await wait(`document.getElementById('application-status').textContent.includes('saved in the database')`);
  assert.equal((await (await fetch(origin+'/api/v1/menu')).json()).find(item=>item.application_id==='service').url, 'https://changed.test/');
  console.log("PASS application configuration from menu entry without duplicating navigation");
  await navigate("/webapps", "document.querySelector('#app-cards article')");
  assert.equal(await evaluate(`!!document.getElementById('application-form') || !!document.getElementById('zip-form')`),false);
  assert.ok(await evaluate(`!!document.querySelector('#app-cards a[href="/settings/menu?application=alpha"]')`));
  await evaluate(`document.getElementById('app-switcher').value='alpha';document.getElementById('app-switcher').dispatchEvent(new Event('change'))`);
  await wait(`document.querySelector('iframe[title="Alpha"]')?.contentDocument?.getElementById('note')`);
  assert.equal(await evaluate(`document.querySelector('a[aria-label="Open Alpha in new tab"]').target`),'_blank');
  const marker=await evaluate(`(() => {const f=document.querySelector('iframe[title="Alpha"]');f.contentDocument.getElementById('note').value='retained';return f.contentWindow.marker;})()`);
  await evaluate(`document.getElementById('app-switcher').value='beta';document.getElementById('app-switcher').dispatchEvent(new Event('change'))`);
  await wait(`document.querySelector('iframe[title="Beta"]')?.contentDocument?.getElementById('note')`);
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('iframe[title="Alpha"]')).display`),"none");
  await evaluate(`document.getElementById('app-switcher').value='alpha';document.getElementById('app-switcher').dispatchEvent(new Event('change'))`);
  assert.equal(await evaluate(`document.querySelector('iframe[title="Alpha"]').contentWindow.marker`),marker);
  assert.equal(await evaluate(`document.querySelector('iframe[title="Alpha"]').contentDocument.getElementById('note').value`),"retained");
  await evaluate(`document.getElementById('close-app').click()`);
  assert.equal(await evaluate(`!!document.querySelector('iframe[title="Alpha"]')`),false);
  assert.deepEqual(errors,[]);
  console.log("PASS workspace switching, state retention and closing sessions; no JavaScript exceptions");
}
main().catch(error => {console.error(error.stack || error);process.exitCode=1;}).finally(async()=>{
  for(const process of [browser,server]) if(process && process.exitCode===null) {
    process.kill("SIGTERM");
    await Promise.race([once(process,"exit"),new Promise(resolve=>setTimeout(resolve,3000))]);
    if(process.exitCode===null) process.kill("SIGKILL");
  }
  fs.rmSync(directory,{recursive:true,force:true});
});
