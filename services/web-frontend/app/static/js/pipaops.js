'use strict';

// PipaOps Contact page: call-to-action buttons fill in the inquiry form; the form is checked here with
// the same rules as the communication service, which checks it again and stores (and mails) the inquiry.
window.myStock.page(function (scope) {
  const root = document.getElementById('pipaops');
  if (!root) return;

  const form = document.getElementById('inquiry-form');
  const section = document.getElementById('inquiry');
  const done = root.querySelector('[data-inquiry-done]');
  const errorBox = root.querySelector('[data-inquiry-error]');
  const submit = root.querySelector('[data-inquiry-submit]');
  const counter = root.querySelector('[data-counter]');
  const actions = JSON.parse(root.dataset.actions || '{}');
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const EMAIL_RE = /^[^\s@<>()",;:]+@[^\s@<>()",;:]+\.[a-z]{2,}$/i;
  const MOBILE_RE = /^\+?[0-9][0-9 ()-]{5,38}$/;
  const FIELDS = {
    full_name: (v) => (v.length < 2 ? 'Enter your full name.' : ''),
    organization: (v) => (v.length < 2 ? 'Enter your organisation name.' : ''),
    email: (v) => (!v ? 'Enter your email address.' : (EMAIL_RE.test(v) ? '' : 'Enter a valid email address, for example name@company.com.')),
    mobile: (v) => (!v || MOBILE_RE.test(v) ? '' : 'Use digits, spaces, dashes or brackets, optionally starting with +.'),
    service: (v) => (v ? '' : 'Choose the service you are interested in.'),
    subject: (v) => (v.length < 3 ? 'Enter a subject (at least 3 characters).' : ''),
    message: (v) => (v.length < 10 ? 'Tell us a little more (at least 10 characters).' : ''),
  };

  const field = (name) => form.elements.namedItem(name);
  const value = (name) => field(name).value.trim();

  function setFieldError(name, message) {
    const input = field(name);
    const slot = form.querySelector(`[data-error-for="${name}"]`);
    if (slot) slot.textContent = message || '';
    input.toggleAttribute('aria-invalid', Boolean(message));
    if (message && slot) {
      slot.id = slot.id || `err-${name}`;
      input.setAttribute('aria-describedby', slot.id);
    } else {
      input.removeAttribute('aria-describedby');
    }
  }

  function check(name) {
    const message = FIELDS[name](value(name));
    setFieldError(name, message);
    return !message;
  }

  function showError(message) {
    errorBox.textContent = message || '';
    errorBox.hidden = !message;
  }

  function goToForm(preset) {
    if (preset) {
      if (preset.service) field('service').value = preset.service;
      if (preset.subject) field('subject').value = preset.subject;
      for (const name of ['service', 'subject']) if (value(name)) setFieldError(name, '');
    }
    if (!done.hidden) { done.hidden = true; form.hidden = false; }
    section.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    const first = ['full_name', 'organization', 'email', 'message'].map(field).find((input) => !input.value.trim());
    (first || field('message')).focus({ preventScroll: true });
  }

  for (const link of root.querySelectorAll('[data-inquiry-action]')) {
    link.addEventListener('click', (event) => {
      event.preventDefault();
      goToForm(actions[link.dataset.inquiryAction]);
    });
  }
  for (const link of root.querySelectorAll('[data-inquiry-service]')) {
    link.addEventListener('click', (event) => {
      event.preventDefault();
      goToForm({ service: link.dataset.inquiryService });
    });
  }

  // Check a field when the person leaves it, and again as they fix it.
  for (const name of Object.keys(FIELDS)) {
    const input = field(name);
    input.addEventListener('blur', () => { if (value(name) || input.hasAttribute('aria-invalid')) check(name); });
    input.addEventListener('input', () => { if (input.hasAttribute('aria-invalid')) check(name); });
  }
  const message = field('message');
  const count = () => { counter.textContent = `${message.value.length} / ${message.maxLength}`; };
  message.addEventListener('input', count);
  count();

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    showError('');
    const invalid = Object.keys(FIELDS).filter((name) => !check(name));
    if (invalid.length) {
      field(invalid[0]).focus();
      return;
    }
    const body = {};
    for (const name of Object.keys(FIELDS)) body[name] = value(name);
    if (!body.mobile) body.mobile = null;

    submit.disabled = true;
    submit.classList.add('busy');
    try {
      const res = await fetch(root.dataset.api, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json', 'x-csrf-token': csrf },
        body: JSON.stringify(body),
        signal: scope.signal,
      });
      if (res.status === 401) { window.location.href = '/login'; return; }
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        const detail = data && data.detail;
        if (Array.isArray(detail)) {
          // Field errors from the service: show them next to their fields.
          for (const err of detail) {
            const name = Array.isArray(err.loc) ? err.loc[err.loc.length - 1] : '';
            if (FIELDS[name]) setFieldError(name, FIELDS[name](value(name)) || err.msg);
          }
          showError('Please correct the highlighted fields.');
        } else {
          showError(typeof detail === 'string' ? detail : 'Your inquiry could not be sent. Please try again in a moment.');
        }
        return;
      }
      const text = root.querySelector('[data-inquiry-done-text]');
      text.textContent = `Reference ${String(data.inquiry_id).slice(0, 8).toUpperCase()}. `
        + `We will reply to ${body.email}.`;
      form.reset();
      count();
      form.hidden = true;
      done.hidden = false;
      done.focus({ preventScroll: true });
      section.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    } catch (err) {
      if (err.name !== 'AbortError') showError('Your inquiry could not be sent. Check your connection and try again.');
    } finally {
      submit.disabled = false;
      submit.classList.remove('busy');
    }
  });

  root.querySelector('[data-inquiry-again]').addEventListener('click', () => {
    done.hidden = true;
    form.hidden = false;
    goToForm(null);
  });
});
