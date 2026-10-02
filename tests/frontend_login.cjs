const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('src/app/frontend/static/js/auth.js', 'utf8');
async function redirect(next, expected) {
  let submit, destination;
  const form = {addEventListener: (_, handler) => { submit = handler; }};
  vm.runInNewContext(source, {
    document: {getElementById: id => id === 'login-form' ? form : null},
    location: {origin: 'https://example.test', search: next === null ? '' : `?next=${encodeURIComponent(next)}`,
      assign: value => { destination = value; }},
    URL, URLSearchParams, FormData: class { *[Symbol.iterator]() {} },
    fetch: async () => ({ok: true, status: 200, json: async () => ({})}),
  });
  await submit({preventDefault() {}, currentTarget: {querySelector: () => ({disabled: false})}});
  assert.equal(destination, expected, String(next));
}
(async () => {
  for (const next of [null, '', 'https://evil.test/', '//evil.test/', '/\\evil.test/',
    'javascript:alert(1)', '/login', '/login?next=/account', '//[invalid']) {
    await redirect(next, '/');
  }
  await redirect('/notes?tag=a%26b&page=2#item', '/notes?tag=a%26b&page=2#item');
  await redirect('/account', '/account');
})().catch(error => { console.error(error); process.exitCode = 1; });
