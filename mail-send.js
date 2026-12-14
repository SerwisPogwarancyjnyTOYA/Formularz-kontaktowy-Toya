/* Wysyłka zapytania jednym kliknięciem (krok 4).
 * Wysyła temat i treść z formularza do Google Apps Script (scripts/pgw-wysylka-formularza.gs),
 * który przekazuje je na Gmail serwisu. Gdy w config.js nie ma `mailEndpoint`,
 * nic się nie zmienia: zostaje kopiowanie treści jak dotąd.
 */
(() => {
  'use strict';
  const CONFIG = window.PGW_CONFIG || {};
  const endpoint = String(CONFIG.mailEndpoint || '').trim();
  const $ = (id) => document.getElementById(id);
  const card = $('sendCard');
  if (!card || !/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(endpoint)) return;

  const btn = $('sendMail');
  const consent = $('sendConsent');
  const status = $('sendStatus');
  const hp = $('sendHp');
  const form = $('customerForm');
  let sentBody = '';

  card.hidden = false;
  document.body.classList.add('mail-send-enabled');

  const ERRORS = {
    no_contact: 'Podaj poprawny email albo telefon (krok 3).',
    no_consent: 'Zaznacz zgodę na przetwarzanie danych.',
    rate_limit: 'Chwilowo za dużo zapytań. Spróbuj za kilka minut albo skopiuj treść i wyślij ją ze swojej poczty.',
    quota: 'Dzienny limit wysyłki został wyczerpany. Skopiuj treść poniżej i wyślij ją ze swojej poczty.',
    empty: 'Treść zapytania jest pusta. Wróć do poprzednich kroków.'
  };

  function setStatus(text, mode) {
    status.textContent = text;
    status.className = 'send-status' + (mode ? ' ' + mode : '');
  }
  function refresh() {
    const body = ($('mailBody') || {}).value || '';
    const already = sentBody && sentBody === body;
    btn.disabled = !consent.checked || !body.trim() || already || btn.dataset.busy === '1';
  }

  consent.addEventListener('change', refresh);
  // Treść maila zmienia się, gdy klient poprawi dane — wtedy można wysłać ponownie.
  new MutationObserver(refresh).observe(document.body, { subtree: true, attributes: true, attributeFilter: ['class'] });
  document.addEventListener('input', refresh, true);

  btn.addEventListener('click', async () => {
    const f = Object.fromEntries(new FormData(form).entries());
    const body = $('mailBody').value;
    const payload = {
      subject: $('mailSubject').value,
      body,
      contactName: f.contactName || '',
      contactEmail: f.contactEmail || '',
      contactPhone: f.contactPhone || '',
      devices: ($('mailSubject').value.split('—')[1] || '').trim(),
      consent: consent.checked === true,
      website: hp ? hp.value : '',
      page: location.href.split('#')[0].split('?')[0],
      version: CONFIG.version || ''
    };
    btn.dataset.busy = '1';
    refresh();
    setStatus('Wysyłam zapytanie…', 'busy');
    try {
      // text/plain = bez zapytania wstępnego CORS; Apps Script odczyta JSON z treści.
      const res = await fetch(endpoint, { method: 'POST', body: JSON.stringify(payload), redirect: 'follow' });
      const out = await res.json();
      if (!out.ok) throw new Error(out.error || 'server');
      sentBody = body;
      setStatus(`Wysłano. Numer zgłoszenia: ${out.id}. Serwis odpowie na podany email lub telefon.`, 'ok');
      document.body.classList.add('mail-sent');
    } catch (err) {
      const msg = ERRORS[err && err.message] ||
        'Nie udało się wysłać (brak połączenia lub błąd serwera). Skopiuj treść poniżej i wyślij ją na adres serwisu ze swojej poczty.';
      setStatus(msg, 'error');
    } finally {
      btn.dataset.busy = '';
      refresh();
    }
  });

  refresh();
})();
