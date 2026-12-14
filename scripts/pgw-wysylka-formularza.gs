/**
 * PGW — wysyłka zapytań z formularza na Gmail serwisu.
 *
 * Wdrożenie (jednorazowo, na koncie serwispogwarancyjnytoya@gmail.com):
 *   1. https://script.google.com → Nowy projekt → wklej ten plik (zamiast Code.gs).
 *   2. Uruchom funkcję `testWysylki` (▶). Google poprosi o zgody: wysyłanie maili
 *      i arkusz z rejestrem. Na Gmail serwisu przyjdzie mail testowy.
 *   3. Wdróż → Nowe wdrożenie → Typ: Aplikacja internetowa.
 *      Wykonuj jako: Ja. Kto ma dostęp: Każdy. → Wdróż.
 *   4. Skopiuj adres URL kończący się na /exec i wpisz go w config.js
 *      jako `mailEndpoint`.
 *   Przy zmianie tego pliku: Wdróż → Zarządzaj wdrożeniami → Edytuj → Nowa wersja
 *   (adres /exec zostaje ten sam).
 */

const PGW_MAIL = {
  TO: 'serwispogwarancyjnytoya@gmail.com',
  SENDER_NAME: 'Formularz Serwis Pogwarancyjny TOYA',
  MAX_PER_HOUR: 30,          // ochrona przed spamem / nadużyciem
  MAX_BODY: 20000,           // znaków treści
  DUPLICATE_WINDOW_S: 600,   // ta sama treść w ciągu 10 min = duplikat
  CONFIRM_TO_CUSTOMER: false, // true = klient dostaje kopię (zużywa limit 100 maili/dzień)
  LOG_SHEET_NAME: 'Zgłoszenia z formularza PGW'
};

function doGet() {
  return json_({ ok: true, service: 'pgw-formularz', quotaLeft: MailApp.getRemainingDailyQuota() });
}

function doPost(e) {
  try {
    const raw = (e && e.postData && e.postData.contents) || '{}';
    if (raw.length > PGW_MAIL.MAX_BODY * 2) return json_({ ok: false, error: 'too_large' });
    const data = JSON.parse(raw);

    // Pułapka na boty: ukryte pole wypełniają tylko automaty. Udajemy sukces.
    if (data.website) return json_({ ok: true, id: 'PGW-OK' });

    const subject = clean_(data.subject, 200) || 'Zapytanie o części';
    const body = clean_(data.body, PGW_MAIL.MAX_BODY);
    const name = clean_(data.contactName, 200);
    const email = clean_(data.contactEmail, 200);
    const phone = clean_(data.contactPhone, 60);
    if (!body) return json_({ ok: false, error: 'empty' });
    if (!isEmail_(email) && phone.replace(/\D/g, '').length < 9) return json_({ ok: false, error: 'no_contact' });
    if (data.consent !== true) return json_({ ok: false, error: 'no_consent' });

    const cache = CacheService.getScriptCache();
    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      const hourKey = 'n-' + Utilities.formatDate(new Date(), 'Europe/Warsaw', 'yyyyMMddHH');
      const count = Number(cache.get(hourKey) || 0);
      if (count >= PGW_MAIL.MAX_PER_HOUR) return json_({ ok: false, error: 'rate_limit' });
      const dupKey = 'd-' + digest_(body);
      const dupId = cache.get(dupKey);
      if (dupId) return json_({ ok: true, id: dupId, duplicate: true });
      if (MailApp.getRemainingDailyQuota() < 1) return json_({ ok: false, error: 'quota' });

      const id = 'PGW-' + Utilities.formatDate(new Date(), 'Europe/Warsaw', 'yyMMdd-HHmm') + '-' +
        Math.random().toString(36).slice(2, 5).toUpperCase();
      const footer = '\n\n---\nNumer zgłoszenia: ' + id +
        '\nWysłano z formularza: ' + clean_(data.page, 300) +
        '\nWersja formularza: ' + clean_(data.version, 80) +
        (isEmail_(email) ? '\nOdpowiedź na ten mail trafi do klienta: ' + email : '\nKlient nie podał emaila — kontakt telefoniczny: ' + phone);

      const options = { name: PGW_MAIL.SENDER_NAME };
      if (isEmail_(email)) options.replyTo = email;
      MailApp.sendEmail(PGW_MAIL.TO, '[' + id + '] ' + subject, body + footer, options);

      cache.put(hourKey, String(count + 1), 3600);
      cache.put(dupKey, id, PGW_MAIL.DUPLICATE_WINDOW_S);

      if (PGW_MAIL.CONFIRM_TO_CUSTOMER && isEmail_(email)) {
        MailApp.sendEmail(email, 'Otrzymaliśmy Twoje zapytanie ' + id,
          'Dzień dobry,\n\ndziękujemy za zapytanie. Odpowiemy najszybciej, jak to możliwe.\n\nKopia zapytania:\n\n' + body,
          { name: PGW_MAIL.SENDER_NAME, replyTo: PGW_MAIL.TO });
      }
      logRow_([new Date(), id, subject, name, email, phone, clean_(data.devices, 500), body.length]);
      return json_({ ok: true, id: id });
    } finally {
      lock.releaseLock();
    }
  } catch (err) {
    console.error(err);
    return json_({ ok: false, error: 'server' });
  }
}

/** Uruchom ręcznie raz po wklejeniu: nada zgody i wyśle mail testowy. */
function testWysylki() {
  const fake = { postData: { contents: JSON.stringify({
    subject: 'TEST — zapytanie z formularza',
    body: 'To jest test wysyłki z Apps Script.\nJeśli ten mail dotarł, backend działa.',
    contactName: 'Test', contactEmail: PGW_MAIL.TO, contactPhone: '', consent: true,
    page: 'test', version: 'test', devices: 'TEST'
  }) } };
  Logger.log(doPost(fake).getContent());
  Logger.log('Rejestr zgłoszeń: ' + logSheet_().getParent().getUrl());
}

// ---------- pomocnicze ----------
function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
function clean_(v, max) {
  return String(v == null ? '' : v).replace(/\r\n?/g, '\n').replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '').trim().slice(0, max);
}
function isEmail_(v) { return /^[^\s@<>]+@[^\s@<>]+\.[a-z]{2,}$/i.test(v || ''); }
function digest_(s) {
  return Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, s)).slice(0, 32);
}
function logSheet_() {
  const props = PropertiesService.getScriptProperties();
  let id = props.getProperty('LOG_SHEET_ID');
  let ss = null;
  if (id) { try { ss = SpreadsheetApp.openById(id); } catch (e) { ss = null; } }
  if (!ss) {
    ss = SpreadsheetApp.create(PGW_MAIL.LOG_SHEET_NAME);
    ss.getSheets()[0].appendRow(['Data', 'Numer', 'Temat', 'Kontakt', 'Email', 'Telefon', 'Urządzenia', 'Długość treści']);
    props.setProperty('LOG_SHEET_ID', ss.getId());
  }
  return ss.getSheets()[0];
}
function logRow_(row) {
  // Tekst od klienta zaczynający się od = + - @ nie może stać się formułą w arkuszu.
  const safe = row.map(v => (typeof v === 'string' && /^[=+\-@]/.test(v)) ? "'" + v : v);
  try { logSheet_().appendRow(safe); } catch (e) { console.error('Rejestr: ' + e); }
}
