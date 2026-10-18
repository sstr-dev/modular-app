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
  server = spawn(path.join(root, ".venv/bin/python"), ["tests/frontend_server.py", directory, "--auth"], {cwd:root, env:{...process.env, BRAND_NAME:"Example Company with a long brand name", BRAND_LOGO_TYPE:"file", BRAND_LOGO:brandLogoFile}, stdio:["ignore", "pipe", "inherit"]});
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
  await command("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:true},sessionId);
  await navigate("/login", "document.getElementById('login-form')");
  assert.equal(await evaluate(`document.querySelector('.brand-name').textContent`), 'Example Company with a long brand name');
  assert.equal(await evaluate(`getComputedStyle(document.getElementById('main-menu')).display`), 'none');
  assert.equal(await evaluate(`document.querySelectorAll('#main-menu a').length`), 0);
  for (const theme of ['white', 'dark']) {
    await evaluate(`(() => {const button=document.getElementById('theme-switcher');for(let i=0;i<3 && button.value!==${JSON.stringify(theme)};i++) button.click();})()`);
    await wait(`document.documentElement.dataset.theme === ${JSON.stringify(theme)}`);
    assert.equal(await evaluate(`document.documentElement.scrollWidth <= window.innerWidth`), true);
  }
  const loginShot = await command("Page.captureScreenshot", {format:"png"},sessionId);
  fs.writeFileSync('/tmp/modular-auth-login.png', Buffer.from(loginShot.data,'base64'));
  await command("Emulation.setDeviceMetricsOverride", {width:1280,height:900,deviceScaleFactor:1,mobile:false},sessionId);
  await evaluate(`document.querySelector('[name="username"]').value='admin';document.querySelector('[name="password"]').value='browser-test-password';document.getElementById('login-form').requestSubmit()`);
  await wait(`location.pathname === '/' && document.querySelector('main')`);
  await navigate("/settings/access", "document.getElementById('roles')?.textContent.includes('Administrators')");
  const adminShot = await command("Page.captureScreenshot", {format:"png"},sessionId);
  fs.writeFileSync('/tmp/modular-auth-admin.png', Buffer.from(adminShot.data,'base64'));
  await evaluate(`document.querySelector('#role-form [name="key"]').value='notes-reader';document.querySelector('#role-form [name="name"]').value='Notes readers';document.querySelector('#role-permissions input[value="module:notes:read"]').checked=true;document.getElementById('role-form').requestSubmit()`);
  await wait(`document.getElementById('roles').textContent.includes('Notes readers')`);
  await evaluate(`document.querySelector('#user-form [name="username"]').value='reader';document.querySelector('#user-form [name="display_name"]').value='Test Reader';document.querySelector('#user-form [name="password"]').value='browser-test-password';document.querySelector('#user-roles input[value="user"]').checked=false;document.querySelector('#user-roles input[value="notes-reader"]').checked=true;document.getElementById('user-form').requestSubmit()`);
  await wait(`document.getElementById('users').textContent.includes('Test Reader')`);
  await evaluate(`Array.from(document.querySelectorAll('#users > div')).find(row=>row.textContent.includes('Test Reader')).querySelector('button').click()`);
  assert.equal(await evaluate(`document.querySelector('#user-form [name="username"]').value`), 'reader');
  assert.equal(await evaluate(`document.querySelector('#user-form [name="password"]').required`), false);
  await evaluate(`document.querySelector('#user-form [name="display_name"]').value='Updated Reader';document.getElementById('user-form').requestSubmit()`);
  await wait(`document.getElementById('users').textContent.includes('Updated Reader')`);
  await navigate("/account", "document.querySelector('#key-permissions input')");
  await evaluate(`document.querySelector('#key-form [name="name"]').value='Browser key';document.querySelector('#key-permissions input[value="module:notes:read"]').checked=true;document.getElementById('key-form').requestSubmit()`);
  await wait(`document.getElementById('new-key').value.length > 30 && document.getElementById('credentials').textContent.includes('Browser key')`);
  const token = await evaluate(`document.getElementById('new-key').value`);
  assert.equal((await fetch(origin+'/api/v1/notes', {headers:{Authorization:'Bearer '+token}})).status, 200);
  assert.equal((await fetch(origin+'/api/v1/auth/admin/users', {headers:{Authorization:'Bearer '+token}})).status, 403);
  await evaluate(`document.getElementById('dismiss-key').click()`);
  assert.equal(await evaluate(`document.getElementById('new-key').value`), '');
  await navigate("/", "document.getElementById('user-menu')");
  await evaluate(`document.querySelector('#user-menu summary').click()`);
  assert.equal(await evaluate(`document.getElementById('user-menu').open`), true);
  assert.equal(await evaluate(`document.querySelector('#user-menu a').getAttribute('href')`), '/account');
  assert.equal(await evaluate(`document.querySelector('.user-menu-panel').getBoundingClientRect().right <= innerWidth`), true);
  await evaluate(`document.getElementById('user-menu').dispatchEvent(new KeyboardEvent('keydown', {key:'Escape',bubbles:true}))`);
  assert.equal(await evaluate(`document.getElementById('user-menu').open`), false);
  await evaluate(`document.querySelector('#user-menu summary').click();document.getElementById('navbar-logout').click()`);
  await wait(`location.pathname === '/login' && document.getElementById('login-form')`);
  await command("Page.navigate", {url: origin + "/account"}, sessionId);
  await wait(`location.pathname === '/login' && location.search === '?next=%2Faccount' && document.getElementById('login-form')`);
  await evaluate(`document.querySelector('[name="username"]').value='reader';document.querySelector('[name="password"]').value='browser-test-password';document.getElementById('login-form').requestSubmit()`);
  await wait(`location.pathname === '/account' && document.getElementById('identity')?.textContent.includes('Updated Reader')`);
  assert.equal(await evaluate(`Boolean(document.querySelector('a[href="/settings/access"]'))`), false);
  await navigate("/notes", "document.getElementById('notes-form')");
  assert.equal(await evaluate(`(async () => (await fetch('/api/v1/notes', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:'Denied',text:''})})).status)()`),403);
  await command("Page.enable", {}, sessionId);
  const {identifier} = await command("Page.addScriptToEvaluateOnNewDocument", {source: `
    const original = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await original(...args);
      if (response.url.endsWith('/api/v1/auth/me') && response.ok) {
        return new Response(JSON.stringify({...await response.json(), has_local_password:false}), {headers:{'Content-Type':'application/json'}});
      }
      return response;
    };
  `},sessionId);
  await navigate("/account", "document.getElementById('external-signin-notice')?.hidden === false");
  assert.equal(await evaluate(`getComputedStyle(document.getElementById('local-password-panel')).display`), 'none');
  await command("Page.removeScriptToEvaluateOnNewDocument", {identifier},sessionId);
  assert.deepEqual(errors, []);
  console.log('PASS browser login, role/user editing, API keys, logout and read-only access');
}
main().catch(error => {console.error(error.stack || error);process.exitCode=1;}).finally(async()=>{
  for(const process of [browser,server]) if(process && process.exitCode===null) {
    process.kill("SIGTERM");
    await Promise.race([once(process,"exit"),new Promise(resolve=>setTimeout(resolve,3000))]);
    if(process.exitCode===null) process.kill("SIGKILL");
  }
  fs.rmSync(directory,{recursive:true,force:true});
});
