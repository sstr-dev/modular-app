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
  const brandLogoFile = path.join(directory, 'brand.png');
  fs.writeFileSync(brandLogoFile, Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ1sAAAAASUVORK5CYII=', 'base64'));
  server = spawn(path.join(root, ".venv/bin/python"), ["tests/frontend_server.py", directory], {cwd:root, env:{...process.env, BRAND_NAME:"Example Company with a long brand name", BRAND_LOGO_TYPE:"file", BRAND_LOGO:brandLogoFile}, stdio:["ignore", "pipe", "inherit"]});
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
  await wait(`document.querySelector('.brand-logo img')?.complete && document.querySelector('.brand-logo img').naturalWidth > 0`);
  assert.equal(await evaluate(`document.querySelector('.brand-name').textContent`), 'Example Company with a long brand name');
  assert.ok((await evaluate(`document.title`)).startsWith('Example Company with a long brand name ·'));
  const systemTheme = async (value) => command("Emulation.setEmulatedMedia", {features:[{name:"prefers-color-scheme",value}]},sessionId);
  const chooseTheme = async (value) => evaluate(`(() => {const button=document.getElementById('theme-switcher');for(let i=0;i<3 && button.value!==${JSON.stringify(value)};i++) button.click();})()`);
  for (const [mode, label] of [['white', 'Day'], ['dark', 'Night'], ['auto', 'Auto']]) {
    await evaluate(`document.getElementById('theme-switcher').click()`);
    assert.equal(await evaluate(`document.getElementById('theme-switcher').value`), mode);
    assert.ok((await evaluate(`document.getElementById('theme-switcher').getAttribute('aria-label')`)).startsWith(`Theme: ${label}.`));
    await wait(`document.querySelector('#theme-switcher use').getBBox().width > 0`);
  }
  await systemTheme('light');
  await wait(`document.documentElement.dataset.theme==='white'`);
  assert.equal(await evaluate(`getComputedStyle(document.body).backgroundColor`),'rgb(249, 250, 251)');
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
    if (width < 1024) {
      await evaluate(`document.getElementById('menu-toggle').click()`);
      assert.equal(await evaluate(`document.getElementById('menu-toggle').getAttribute('aria-expanded')`), 'true');
    }
    await evaluate(`document.querySelector('[data-navbar-dropdown]').open=true`);
    await wait(`document.querySelector('.navbar-dropdown').getBoundingClientRect().height > 0`);
    await new Promise(resolve=>setTimeout(resolve,100));
    const rect=await evaluate(`(() => {const d=document.querySelector('[data-navbar-dropdown]'); const p=d.querySelector('ul').getBoundingClientRect(),s=d.querySelector('summary').getBoundingClientRect();return {left:p.left,right:p.right,top:p.top,bottom:s.bottom,width:innerWidth,overflow:document.documentElement.scrollWidth};})()`);
    assert.ok(rect.left>=0 && rect.right<=rect.width && Math.abs(rect.top-rect.bottom)<3,JSON.stringify(rect));
    assert.ok(rect.overflow<=width,JSON.stringify(rect));
    if (width < 1024) {
      await evaluate(`document.querySelector('.menu-backdrop').click()`);
      assert.equal(await evaluate(`getComputedStyle(document.getElementById('main-menu')).visibility`), 'hidden');
      assert.equal(await evaluate(`document.getElementById('menu-toggle').getAttribute('aria-expanded')`), 'false');
    }
  }
  await evaluate(`document.getElementById('menu-toggle').click()`);
  await evaluate(`document.getElementById('menu-toggle').click()`);
  assert.equal(await evaluate(`document.documentElement.dataset.sidebar`), 'icons');
  assert.equal(await evaluate(`document.getElementById('main-menu').getBoundingClientRect().width`), 80);
  await navigate('/tasks/history', "document.getElementById('menu-toggle')");
  assert.equal(await evaluate(`document.documentElement.dataset.sidebar`), 'icons');
  await evaluate(`document.getElementById('menu-toggle').click()`);
  assert.equal(await evaluate(`getComputedStyle(document.getElementById('main-menu')).visibility`), 'hidden');
  console.log("PASS desktop/mobile dropdown positioning");
  await evaluate(`document.body.insertAdjacentHTML('beforeend', '<details id="dropdown-test-a" data-dropdown data-dropdown-close-outside><summary>First</summary><details id="dropdown-test-child" data-dropdown><summary>Child</summary><button>Action</button></details></details><details id="dropdown-test-b" data-dropdown data-dropdown-close-outside><summary>Second</summary><button>Action</button></details>');
    document.getElementById('dropdown-test-a').open=true;
    document.getElementById('dropdown-test-b').open=true;
    document.getElementById('dropdown-test-child').open=true;
    document.querySelector('#dropdown-test-child button').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));`);
  assert.equal(await evaluate(`document.getElementById('dropdown-test-child').open`), false);
  assert.equal(await evaluate(`document.getElementById('dropdown-test-a').open`), true);
  assert.equal(await evaluate(`document.activeElement === document.querySelector('#dropdown-test-child summary')`), true);
  await evaluate(`document.querySelector('#dropdown-test-a summary').click()`);
  assert.equal(await evaluate(`document.getElementById('dropdown-test-b').open`), false);
  await evaluate(`document.getElementById('dropdown-test-a').open=true;document.getElementById('dropdown-test-b').open=true;document.body.click()`);
  assert.equal(await evaluate(`document.querySelectorAll('[id^="dropdown-test-"][open]').length`), 0);
  await evaluate(`document.getElementById('dropdown-test-a').remove();document.getElementById('dropdown-test-b').remove()`);
  console.log('PASS reusable dynamic and nested dropdowns, Escape focus and outside clicks');
  await command("Emulation.setDeviceMetricsOverride",{width:1440,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  await navigate("/settings/menu", "document.getElementById('editor-status')?.textContent.includes('custom links')");
  await wait(`document.getElementById('icon-results').textContent.includes('1288')`);
  assert.equal((await (await fetch(origin + '/static/data/heroicons.json')).json()).length, 1288);
  for (const theme of ['white', 'dark']) {
    await chooseTheme(theme);
    const control = await evaluate(`(() => {const s=getComputedStyle(document.getElementById('menu-form').elements.title);return {border:s.borderTopWidth,style:s.borderTopStyle,color:s.borderTopColor,background:s.backgroundColor};})()`);
    assert.equal(control.border, '1px'); assert.equal(control.style, 'solid'); assert.notEqual(control.color, control.background);
  }
  await chooseTheme('auto');
  await evaluate(`document.getElementById('icon-variant').value='16-solid';document.getElementById('icon-variant').dispatchEvent(new Event('change'));document.getElementById('icon-search').value='academic-cap';document.getElementById('icon-search').dispatchEvent(new Event('input'))`);
  assert.equal(await evaluate(`document.querySelectorAll('.icon-picker-options button').length`), 2);
  await evaluate(`document.querySelector('.icon-picker-options button:not([data-icon=""])').click()`);
  const fullIcon = await evaluate(`document.getElementById('menu-form').elements.icon.value`);
  assert.ok(fullIcon.startsWith('hi:16-solid-'));
  await evaluate(`(() => {const f=document.getElementById('menu-form');f.elements.title.value='Full set icon';f.elements.url.value='/docs';f.requestSubmit();})()`);
  await wait(`document.querySelector('a[aria-label="Full set icon"] use')?.getBBox().width > 0`);
  await wait(`document.getElementById('menu-entries').textContent.includes('Full set icon')`);
  await evaluate(`Array.from(document.querySelectorAll('#menu-entries article')).find(card => card.querySelector('h2').textContent === 'Full set icon').querySelector('button').click()`);
  assert.equal(await evaluate(`document.getElementById('menu-form').elements.icon.value`), fullIcon);
  assert.equal(await evaluate(`document.getElementById('icon-source').value`), 'heroicons');
  await evaluate(`window.confirm=()=>true;document.getElementById('reset-link').click();document.getElementById('icon-source').value='css';document.getElementById('icon-source').dispatchEvent(new Event('change'));document.getElementById('icon-custom').value='fa-solid fa-house';document.getElementById('icon-custom').dispatchEvent(new Event('input'))`);
  assert.equal(await evaluate(`document.querySelector('#icon-preview i').className`), 'fa-solid fa-house');
  await evaluate(`(() => {const f=document.getElementById('menu-form');f.elements.title.value='CSS icon';f.elements.url.value='/docs';f.requestSubmit();})()`);
  await wait(`document.querySelector('a[aria-label="CSS icon"] i.fa-solid.fa-house')`);
  await wait(`document.getElementById('menu-entries').textContent.includes('CSS icon')`);
  await evaluate(`Array.from(document.querySelectorAll('#menu-entries article')).find(card => card.querySelector('h2').textContent === 'CSS icon').querySelector('button').click()`);
  assert.equal(await evaluate(`document.getElementById('icon-source').value`), 'css');
  assert.equal(await evaluate(`document.getElementById('icon-custom').value`), 'fa-solid fa-house');
  await evaluate(`window.confirm=()=>true;document.getElementById('reset-link').click();document.getElementById('icon-source').value='unicode';document.getElementById('icon-source').dispatchEvent(new Event('change'));document.getElementById('icon-custom').value='★';document.getElementById('icon-custom').dispatchEvent(new Event('input'))`);
  assert.equal(await evaluate(`document.getElementById('menu-form').elements.icon.value`), '★');
  assert.equal(await evaluate(`document.getElementById('icon-preview').textContent`), '★');
  await evaluate(`window.confirm=()=>true;document.getElementById('reset-link').click()`);
  await wait(`document.querySelector('[data-icon="heroicons:cog-6-tooth"]')`);
  await evaluate(`document.querySelector('[data-icon="heroicons:cog-6-tooth"]').click()`);
  assert.equal(await evaluate(`document.getElementById('menu-form').elements.icon.value`), 'heroicons:cog-6-tooth');
  await wait(`document.querySelector('#icon-preview use').getBBox().width > 0`);
  await evaluate(`(() => {const f=document.getElementById('menu-form');f.elements.title.value='Picked icon';f.elements.url.value='/docs';f.elements.icon_only.checked=true;f.requestSubmit();})()`);
  await wait(`document.querySelector('a[aria-label="Picked icon"] use')`);
  await wait(`document.querySelector('a[aria-label="Picked icon"] use').getBBox().width > 0`);
  assert.equal(await evaluate(`document.querySelector('a[aria-label="Picked icon"] use').getAttribute('href')`), '/static/images/heroicons.svg#cog-6-tooth');
  await wait(`document.getElementById('menu-entries').textContent.includes('Picked icon')`);
  await evaluate(`Array.from(document.querySelectorAll('#menu-entries article')).find(card => card.querySelector('h2').textContent === 'Picked icon').querySelector('button').click()`);
  assert.equal(await evaluate(`document.querySelector('[data-icon="heroicons:cog-6-tooth"]').getAttribute('aria-pressed')`), 'true');
  await evaluate(`window.confirm=()=>true;document.getElementById('reset-link').click()`);
  assert.equal(await evaluate(`document.querySelector('[data-icon=""]').getAttribute('aria-pressed')`), 'true');
  assert.equal(await evaluate(`document.getElementById('icon-preview').textContent`), '');
  await evaluate(`(() => {const f=document.getElementById('menu-form');f.elements.title.value='Browser icon';f.elements.url.value='/docs';f.elements.icon.value='⚙';f.elements.icon_only.checked=true;f.requestSubmit();})()`);
  await wait(`document.querySelector('a[aria-label="Browser icon"]')`);
  assert.equal(await evaluate(`document.querySelector('a[aria-label="Browser icon"]').textContent.trim()`),"⚙");
  await evaluate(`window.applicationEditor.open();(() => {const f=document.getElementById('application-form');f.elements.id.value='service';f.elements.name.value='Managed service';f.elements.method.value='link';f.elements.method.dispatchEvent(new Event('change'));f.elements.url.value='https://first.test/';f.requestSubmit();})()`);
  await wait(`document.getElementById('application-status').textContent.includes('Application saved') && document.getElementById('menu-form').elements.application_id.value==='service'`);
  await evaluate(`document.getElementById('menu-form').elements.title.value='Managed service';document.getElementById('menu-form').requestSubmit()`);
  await wait(`document.querySelector('a[aria-label="Managed service"]') || document.querySelector('nav').textContent.includes('Managed service')`);
  assert.equal((await (await fetch(origin+'/api/v1/menu')).json()).find(item=>item.title==='Managed service').application_id, 'service');
  console.log("PASS shared application form and database-linked menu entry");
  await navigate("/tools/docs", "document.querySelector('iframe')?.contentDocument?.getElementById('swagger-ui')");
  assert.ok(await evaluate(`!!document.querySelector('nav[aria-label="Main menu"]')`));
  for (const width of [1440, 390]) {
    await command("Emulation.setDeviceMetricsOverride", {width,height:900,deviceScaleFactor:1,mobile:false},sessionId);
    const geometry = await evaluate(`(() => {const f=document.querySelector('iframe').getBoundingClientRect();const h=document.querySelector('header').getBoundingClientRect();const a=document.querySelector('a[aria-label="Open in new tab"]');return {left:f.left,right:f.right,top:f.top,bottom:f.bottom,header:h.bottom,width:innerWidth,height:innerHeight,external:a?.getAttribute('href'),overflow:document.documentElement.scrollHeight};})()`);
    assert.ok(Math.abs(geometry.top-geometry.header)<1 && Math.abs(geometry.bottom-geometry.height)<1,JSON.stringify(geometry));
    assert.equal(geometry.left,width >= 1024 ? 290 : 0); assert.equal(geometry.right,width);
    assert.equal(geometry.external,'/docs'); assert.ok(geometry.overflow<=900);
  }
  await command("Emulation.setDeviceMetricsOverride", {width:1440,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  await wait(`document.documentElement.dataset.sidebar === "expanded"`);
  console.log("PASS full-viewport embedded page and navbar new-tab action on desktop/mobile");
  await evaluate(`document.getElementById('menu-toggle').click()`);
  assert.equal(await evaluate(`document.documentElement.dataset.sidebar`), 'icons');
  assert.equal(await evaluate(`document.querySelector('iframe').getBoundingClientRect().left`), 80);
  assert.equal(await evaluate(`getComputedStyle(document.querySelector('#main-menu .nav-label')).display`), 'none');
  assert.ok(await evaluate(`Array.from(document.querySelectorAll('#main-menu a, #main-menu summary')).every(node => node.querySelector('.nav-icon') && node.getAttribute('aria-label'))`));
  assert.equal((await fetch(origin + '/static/images/heroicons.svg')).status, 200);
  assert.equal(await evaluate(`(async () => {
    const response = await fetch('/static/images/heroicons.svg');
    const svg = new DOMParser().parseFromString(await response.text(), 'image/svg+xml');
    return svg.querySelector('parsererror') === null;
  })()`), true);
  await wait(`document.querySelector('#menu-toggle use').getBBox().width > 0`);
  await wait(`Array.from(document.querySelectorAll('#main-menu > a use, #main-menu > details > summary use')).every(icon => icon.getBBox().width > 0)`);
  await navigate('/tools/docs', "document.querySelector('iframe')?.contentDocument?.getElementById('swagger-ui')");
  assert.equal(await evaluate(`document.documentElement.dataset.sidebar`), 'icons');
  assert.equal(await evaluate(`document.querySelector('iframe').getBoundingClientRect().left`), 80);
  await evaluate(`document.getElementById('menu-toggle').click()`);
  assert.equal(await evaluate(`document.querySelector('iframe').getBoundingClientRect().left`), 0);
  await navigate('/', "document.getElementById('dashboard-refresh')");
  assert.equal(await evaluate(`document.getElementById('menu-toggle').getAttribute('aria-expanded')`), 'false');
  assert.equal(await evaluate(`getComputedStyle(document.getElementById('main-menu')).visibility`), 'hidden');
  await evaluate(`document.getElementById('menu-toggle').click()`);
  await navigate("/tools/flask", "document.querySelector('iframe')?.contentDocument?.body.textContent.includes('Task')");
  assert.equal(await evaluate(`document.getElementById('menu-toggle').getAttribute('aria-expanded')`), 'true');
  assert.equal(await evaluate(`document.querySelector('iframe').getBoundingClientRect().left`), 290);
  await command("Emulation.setDeviceMetricsOverride", {width:390,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  await evaluate(`document.getElementById('menu-toggle').click()`);
  assert.equal(await evaluate(`getComputedStyle(document.getElementById('main-menu')).visibility`), 'visible');
  await evaluate(`document.querySelector('.menu-backdrop').click()`);
  assert.equal(await evaluate(`document.getElementById('menu-toggle').getAttribute('aria-expanded')`), 'false');
  await command("Emulation.setDeviceMetricsOverride", {width:1440,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  console.log("PASS consistent sidebar, persisted desktop toggle and mobile frame navigation");

  await navigate("/tools/websocket", "document.getElementById('connect')");
  await evaluate(`document.getElementById('connect').click()`);
  await wait(`document.getElementById('modules').textContent.includes('tasks')`);
  await evaluate(`document.getElementById('method').value='tasks.add';document.getElementById('params').value=JSON.stringify({payload:{a:4,b:6}});document.getElementById('rpc-form').requestSubmit()`);
  await wait(`document.getElementById('message-log').textContent.includes('"sum": 10')`);
  console.log("PASS WebSocket discovery and task execution");

  await navigate("/settings/menu?application=service", "document.getElementById('application-editor')?.open && document.getElementById('application-form').elements.id.value==='service'");
  assert.equal(await evaluate(`document.getElementById('save-link').textContent`), 'Save changes');
  await evaluate(`document.getElementById('application-form').elements.url.value='https://changed.test/';document.getElementById('application-form').requestSubmit()`);
  await wait(`document.getElementById('application-status').textContent.includes('Application saved')`);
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
  for (const title of ['Beta', 'Alpha']) {
    const response = await fetch(origin + '/api/v1/menu', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({title, url:'/docs', group:`Sorting / ${title}`})});
    assert.equal(response.status, 201);
  }
  await navigate('/settings/menu', "document.getElementById('menu-order-form')");
  const topKeys = () => evaluate(`Array.from(document.querySelector('#menu-order-form > [data-order-list]').children).map(item => item.dataset.orderKey)`);
  const beforeOrder = await topKeys();
  await evaluate(`document.querySelector('#menu-order-form > [data-order-list]').children[1].querySelector('[data-move="up"]').click()`);
  const afterOrder = await topKeys();
  assert.deepEqual(afterOrder.slice(0,2), [beforeOrder[1], beforeOrder[0]]);
  await evaluate(`Array.from(document.querySelectorAll('[data-order-key]')).find(item => item.dataset.orderKey === 'Sorting / Beta').querySelector('[data-move="up"]').click()`);
  await evaluate(`document.getElementById('menu-order-form').requestSubmit()`);
  await wait(`document.getElementById('menu-order-status')?.textContent === ''`);
  const savedOrder = await (await fetch(origin + '/api/v1/menu/ordering')).json();
  assert.equal(savedOrder.priorities[afterOrder[0]], 0);
  assert.equal(savedOrder.priorities['Sorting / Beta'], 0);
  assert.equal(savedOrder.priorities['Sorting / Alpha'], 1);
  assert.deepEqual(await topKeys(), afterOrder);
  await evaluate(`document.getElementById('menu-order-mode').value='name';document.getElementById('menu-order-mode').dispatchEvent(new Event('change'))`);
  assert.equal(await evaluate(`Array.from(document.querySelectorAll('[data-move]')).every(button => button.disabled)`), true);
  await evaluate(`document.getElementById('menu-order-form').requestSubmit()`);
  await wait(`document.getElementById('menu-order-status')?.textContent === '' && document.getElementById('menu-order-mode').value === 'name'`);
  assert.deepEqual((await (await fetch(origin + '/api/v1/menu/ordering')).json()).priorities, savedOrder.priorities);
  await evaluate(`document.getElementById('menu-order-mode').value='manual';document.getElementById('menu-order-mode').dispatchEvent(new Event('change'));document.getElementById('menu-order-form').requestSubmit()`);
  await wait(`document.getElementById('menu-order-status')?.textContent === '' && document.getElementById('menu-order-mode').value === 'manual'`);
  assert.deepEqual(await topKeys(), afterOrder);
  console.log('PASS editor group and nested-group ordering, save, automatic mode and restoration');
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
