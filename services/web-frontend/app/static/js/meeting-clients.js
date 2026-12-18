'use strict';

// Settings → Meeting clients: Teams, Google Meet, Zoom, Slack and Calendar panels.
// Same pattern as Sign-in configuration: one panel open at a time, Test connection, Save (which tests
// before enabling). Values are written with .value / textContent only.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const { api, el } = window.myStock;
  const MASK = '********';
  const DIRECTORY = { ad: 'Active Directory', ldap: 'LDAP', sso: 'single sign-on (email address)' };

  function initMeetingClients() {
    const card = document.getElementById('meeting-clients');
    if (!card) return;
    const endpoint = card.dataset.endpoint;
    const panels = [...card.querySelectorAll('[data-integration].signin-panel')];
    let directory = null;

    for (const panel of panels) {
      panel.addEventListener('toggle', () => {
        if (panel.open) for (const other of panels) if (other !== panel) other.open = false;
      });
    }

    const fields = (form) => [...form.querySelectorAll('[data-kind]')];
    function readForm(form) {
      const values = {};
      for (const input of fields(form)) {
        if (input.closest('[hidden]')) continue;
        values[input.name] = input.dataset.kind === 'checkbox' ? String(input.checked) : input.value.trim();
      }
      return values;
    }

    function controller(panel) {
      const form = panel.querySelector('form');
      const result = form.querySelector('[data-test-result]');
      const success = form.querySelector('[data-success]');
      const errorNode = form.querySelector('[data-error]');
      const statusNode = form.querySelector('[data-status]');
      const provider = form.querySelector('[name="provider"]');
      const group = form.querySelector('[name="allowed_group_cn"]');

      const say = (text) => { statusNode.textContent = text || ''; };
      function message(kind, text) {
        success.hidden = kind !== 'ok' || !text;
        success.textContent = kind === 'ok' ? text : '';
        errorNode.hidden = kind !== 'error' || !text;
        errorNode.textContent = kind === 'error' ? text : '';
      }
      function showTest(report) {
        result.replaceChildren();
        result.hidden = !report;
        if (!report) return;
        for (const step of report.steps) {
          result.append(el('li', `${step.ok ? '✓' : '✗'} ${step.message}`, { class: step.ok ? 'ok' : 'fail' }));
        }
      }
      // CalDAV fields only matter for the CalDAV calendar service.
      function syncProvider() {
        if (!provider) return;
        for (const box of form.querySelectorAll('[data-caldav]')) box.hidden = provider.value !== 'caldav';
      }
      if (provider) provider.addEventListener('change', syncProvider);

      function fill(item) {
        for (const input of fields(form)) {
          const value = item.values[input.name];
          if (input.dataset.kind === 'checkbox') input.checked = String(value).toLowerCase() === 'true';
          else if (input.dataset.kind === 'secret') {
            input.value = '';
            input.placeholder = value === MASK ? 'Saved. Leave blank to keep it' : '';
          } else input.value = value ?? (input.name === 'user_mapping' ? 'email' : '');
        }
        const badge = panel.querySelector('[data-badge]');
        badge.textContent = item.enabled ? 'Enabled' : (item.configured ? 'Disabled' : 'Not configured');
        badge.className = `badge ${item.enabled ? 'on' : 'off'}`;
        const v = item.values;
        const id = v.azure_tenant_id || v.delegated_admin || v.account_id || v.default_channel
          || (v.provider ? provider.selectedOptions[0].textContent.replace(/ \(.*\)$/, '') : '');
        panel.querySelector('[data-summary]').textContent = item.configured
          ? [id, v.user_mapping === 'upn' ? 'matched by UPN' : 'matched by email', v.allowed_group_cn ? `group ${v.allowed_group_cn}` : 'everyone']
            .filter(Boolean).join(' · ')
          : '';
        syncProvider();
        if (group) {
          const directoryOn = directory === 'ad' || directory === 'ldap';
          group.disabled = !directoryOn && !group.value;
          group.title = directoryOn ? '' : 'Enable Active Directory or LDAP sign-in first';
        }
      }

      form.querySelector('[data-test]').addEventListener('click', async () => {
        message();
        say('Testing…');
        try {
          const report = await api(`${endpoint}/${panel.dataset.integration}/test`, { method: 'POST', json: { values: readForm(form) } });
          showTest(report);
          message(report.ok ? 'ok' : 'error', report.ok ? 'Connection test passed.' : `Connection test failed: ${report.summary}`);
        } catch (err) { message('error', err.message); } finally { say(''); }
      });

      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        message();
        const enabling = form.querySelector('[name="enabled"]').checked;
        say(enabling ? 'Testing and saving…' : 'Saving…');
        try {
          const data = await api(`${endpoint}/${panel.dataset.integration}`, { method: 'PUT', json: { values: readForm(form) } });
          showTest(data.test);
          fill(data.integration);
          message('ok', data.integration.enabled ? `${data.integration.title} is connected and enabled.` : 'Saved.');
          refreshHeader();
        } catch (err) { message('error', err.message); } finally { say(''); }
      });
      return { fill };
    }

    const controllers = Object.fromEntries(panels.map((p) => [p.dataset.integration, controller(p)]));
    let items = [];
    function refreshHeader() {
      api(endpoint).then((data) => {
        items = data.items;
        const on = items.filter((i) => i.enabled).map((i) => i.title);
        card.querySelector('[data-mc-active]').textContent = on.length ? on.join(', ') : 'Nothing yet';
      }).catch(() => {});
    }

    api(endpoint).then((data) => {
      directory = data.directory_method;
      items = data.items;
      card.querySelector('[data-mc-directory]').textContent = directory
        ? DIRECTORY[directory] : 'portal email addresses (no AD/LDAP sign-in is enabled)';
      const on = items.filter((i) => i.enabled).map((i) => i.title);
      card.querySelector('[data-mc-active]').textContent = on.length ? on.join(', ') : 'Nothing yet';
      for (const item of items) if (controllers[item.key]) controllers[item.key].fill(item);
    }).catch((err) => {
      const node = card.querySelector('[data-error]');
      node.textContent = err.message;
      node.hidden = false;
    });
  }

  initMeetingClients();
});
