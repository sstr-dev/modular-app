(() => {
  const namespace = document.getElementById('datastore-namespace');
  const key = document.getElementById('datastore-key');
  const value = document.getElementById('datastore-value');
  const status = document.getElementById('datastore-status');
  const items = document.getElementById('datastore-items');
  const names = document.getElementById('datastore-namespaces');
  const browse = document.getElementById('datastore-browse');
  const edit = document.getElementById('datastore-edit');
  const api = '/api/v1/datastore';
  let busy = false;
  async function request(path, options) {
    const response = await fetch(api + path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string'
      ? data.detail : `Request failed (${response.status})`);
    return data;
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    document.querySelectorAll('#datastore-browse select, #datastore-browse input, #datastore-edit input, #datastore-edit textarea, #datastore-browse button, #datastore-edit button, #datastore-items button')
      .forEach(element => { element.disabled = true; });
    status.textContent = 'Loading…';
    try { await action(); status.textContent = 'Ready'; }
    catch (error) { status.textContent = error.message; }
    finally {
      busy = false;
      document.querySelectorAll('#datastore-browse select, #datastore-browse input, #datastore-edit input, #datastore-edit textarea, #datastore-browse button, #datastore-edit button, #datastore-items button')
        .forEach(element => { element.disabled = false; });
    }
  }
  function query(includeKey) {
    const params = new URLSearchParams({namespace: namespace.value});
    if (includeKey) params.set('key', key.value);
    return '/item?' + params;
  }
  async function refreshNames() {
    const data = await request('/list');
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = data.namespaces.length ? 'Select a namespace' : 'No namespaces yet';
    names.replaceChildren(placeholder, ...data.namespaces.map(name => {
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name;
      return option;
    }));
    names.value = data.namespaces.includes(namespace.value) ? namespace.value : '';
  }
  async function load() {
    const data = await request(query(false));
    items.replaceChildren();
    for (const itemKey of Object.keys(data.value)) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'rounded-lg border border-slate-700 px-4 py-3';
      button.textContent = itemKey;
      button.addEventListener('click', () => run(async () => {
        key.value = itemKey;
        const item = await request(query(true));
        value.value = JSON.stringify(item.value, null, 2);
      }));
      items.append(button);
    }
    if (!items.childElementCount) items.textContent = 'No items in this namespace.';
  }
  function resetItems() {
    items.replaceChildren(); key.value = ''; value.value = 'null';
  }
  names.addEventListener('change', () => {
    namespace.value = names.value;
    resetItems();
    if (namespace.value) run(load);
    else namespace.focus();
  });
  namespace.addEventListener('input', () => {
    names.value = [...names.options].some(option => option.value === namespace.value)
      ? namespace.value : '';
    resetItems();
  });
  browse.addEventListener('submit', event => {
    event.preventDefault(); run(load);
  });
  edit.addEventListener('submit', event => {
    event.preventDefault();
    if (!browse.reportValidity()) return;
    run(async () => {
      await request('/item', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({namespace: namespace.value, key: key.value, value: JSON.parse(value.value)})});
      await refreshNames(); await load();
    });
  });
  document.getElementById('datastore-delete').addEventListener('click', () => {
    if (!browse.reportValidity() || !key.reportValidity()) return;
    if (!confirm(`Delete item "${key.value}" from "${namespace.value}"?`)) return;
    run(async () => { await request(query(true), {method: 'DELETE'}); await load(); });
  });
  document.getElementById('datastore-clear').addEventListener('click', () => {
    if (!browse.reportValidity()) return;
    if (!confirm(`Delete all items from "${namespace.value}"?`)) return;
    run(async () => { await request(query(false), {method: 'DELETE'}); await load(); });
  });
  run(refreshNames);
})();
