'use strict';

// Settings › Configuration data: VM operating systems. The API stores the whole ordered list
// (PUT /api/v1/inventory/vm-os-options), so every add, rename, move and delete saves the new list.
// Values are written with textContent / .value, never innerHTML.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const { api, el } = window.myStock;
  const $ = (id) => document.getElementById(id);
  const icon = (name) => $(`icon-${name}`).content.firstElementChild.cloneNode(true);

  function showError(id, message) {
    const node = $(id);
    if (!node) return;
    node.textContent = message || '';
    node.hidden = !message;
  }

  let toastTimer = null;
  function toast(message) {
    const node = $('cfg-toast');
    node.textContent = message;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 2600);
  }

  function iconBtn(name, label, cls) {
    const b = el('button', null, { type: 'button', class: `icon-btn${cls ? ` ${cls}` : ''}`, 'aria-label': label, title: label });
    b.append(icon(name));
    return b;
  }

  function init() {
    const root = $('vm-os-settings');
    if (!root) return;
    const canWrite = root.dataset.canWrite === 'true';
    const list = $('vm-os-list');
    const q = $('vm-os-q');
    let items = [];
    let isDefault = false;
    let editing = -1;
    let confirming = -1;

    const norm = (name) => name.split(/\s+/).filter(Boolean).join(' ');
    const exists = (name, except) => items.some((n, i) => i !== except && n.toLowerCase() === name.toLowerCase());

    function render() {
      const needle = q.value.trim().toLowerCase();
      list.replaceChildren();
      let shown = 0;
      items.forEach((name, i) => {
        if (needle && !name.toLowerCase().includes(needle)) return;
        shown += 1;
        const li = el('li', null, { class: 'cfg-item' });
        li.append(el('span', String(i + 1), { class: 'cfg-num' }));
        if (editing === i) {
          const form = el('form', null, { class: 'cfg-edit' });
          const input = el('input', null, { name: 'name', maxlength: '255', required: '', 'aria-label': 'Operating system name' });
          input.value = name;
          const save = iconBtn('check', 'Save name', 'ok');
          save.type = 'submit';
          const cancel = iconBtn('close', 'Cancel');
          cancel.addEventListener('click', () => { editing = -1; render(); });
          form.append(input, save, cancel);
          form.addEventListener('submit', (e) => {
            e.preventDefault();
            const next = norm(input.value);
            if (!next) { showError('vm-os-error', 'Type a name.'); return; }
            if (exists(next, i)) { showError('vm-os-error', `${next} is already in the list.`); return; }
            const copy = items.slice();
            copy[i] = next;
            save.disabled = true;
            persist(copy, `Renamed to ${next}`).then((ok) => { if (ok) editing = -1; render(); });
          });
          li.append(form);
          list.append(li);
          setTimeout(() => input.focus(), 0);
          return;
        }
        li.append(el('span', name, { class: 'cfg-name' }));
        if (canWrite) {
          const actions = el('span', null, { class: 'cfg-actions' });
          if (confirming === i) {
            actions.append(el('span', 'Delete?', { class: 'small' }));
            const yes = el('button', 'Delete', { type: 'button', class: 'danger small' });
            yes.addEventListener('click', () => {
              const copy = items.filter((_, j) => j !== i);
              confirming = -1;
              persist(copy, copy.length ? `${name} deleted` : 'List emptied: the built-in defaults are back').then(render);
            });
            const no = el('button', 'Cancel', { type: 'button', class: 'link small' });
            no.addEventListener('click', () => { confirming = -1; render(); });
            actions.append(yes, no);
          } else {
            const up = iconBtn('up', `Move ${name} up`);
            up.disabled = i === 0 || Boolean(needle);
            up.addEventListener('click', () => move(i, -1));
            const down = iconBtn('down', `Move ${name} down`);
            down.disabled = i === items.length - 1 || Boolean(needle);
            down.addEventListener('click', () => move(i, 1));
            const edit = iconBtn('edit', `Rename ${name}`);
            edit.addEventListener('click', () => { editing = i; confirming = -1; showError('vm-os-error'); render(); });
            const del = iconBtn('trash', `Delete ${name}`, 'bad');
            del.addEventListener('click', () => { confirming = i; editing = -1; render(); });
            actions.append(up, down, edit, del);
          }
          li.append(actions);
        }
        list.append(li);
      });
      $('vm-os-count').textContent = String(items.length);
      $('vm-os-empty').hidden = shown > 0;
      $('vm-os-empty').textContent = items.length ? 'No operating systems match.' : 'No operating systems yet.';
      $('vm-os-source').textContent = isDefault ? 'Showing the built-in defaults; any change makes this list your own.' : '';
    }

    function show(data) {
      items = data.items;
      isDefault = data.is_default;
      render();
    }

    async function persist(next, message) {
      showError('vm-os-error');
      try {
        show(await api(root.dataset.endpoint, { method: 'PUT', json: { items: next } }));
        $('vm-os-status').textContent = `Saved ${new Date().toLocaleTimeString()}`;
        toast(message);
        return true;
      } catch (err) {
        showError('vm-os-error', err.message);
        return false;
      }
    }

    function move(i, delta) {
      const copy = items.slice();
      const [name] = copy.splice(i, 1);
      copy.splice(i + delta, 0, name);
      persist(copy, `${name} moved ${delta < 0 ? 'up' : 'down'}`);
    }

    q.addEventListener('input', render);

    const add = $('vm-os-add');
    if (add) {
      add.addEventListener('submit', async (e) => {
        e.preventDefault();
        showError('vm-os-add-error');
        const name = norm(add.elements.name.value);
        if (!name) { showError('vm-os-add-error', 'Type the operating system name.'); add.elements.name.focus(); return; }
        if (exists(name, -1)) { showError('vm-os-add-error', `${name} is already in the list.`); return; }
        const next = add.elements.position.value === 'start' ? [name, ...items] : [...items, name];
        if (await persist(next, `${name} added`)) { add.reset(); add.elements.name.focus(); }
      });
    }

    const reset = $('vm-os-reset');
    if (reset) {
      reset.addEventListener('click', () => { $('vm-os-reset-confirm').hidden = false; });
      $('vm-os-reset-no').addEventListener('click', () => { $('vm-os-reset-confirm').hidden = true; });
      $('vm-os-reset-yes').addEventListener('click', async () => {
        $('vm-os-reset-confirm').hidden = true;
        await persist([], 'Built-in defaults restored');
      });
    }

    api(root.dataset.endpoint).then(show).catch((err) => showError('vm-os-error', err.message));
  }

  init();
});
