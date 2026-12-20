// Public site: the mobile menu toggle. Loaded as a file because the CSP blocks inline scripts.
(function () {
  var b = document.querySelector('.menu-toggle'), m = document.getElementById('mobile-menu');
  if (!b || !m) return;
  b.addEventListener('click', function () {
    var open = m.hasAttribute('hidden');
    m.toggleAttribute('hidden', !open);
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
  });
})();

// Copy buttons: <button data-copy="#id"> copies that input's value (or element's text),
// then reads "Copied!" for two seconds.
document.addEventListener('click', function (e) {
  var btn = e.target.closest('[data-copy]');
  if (!btn) return;
  var src = document.querySelector(btn.getAttribute('data-copy'));
  if (!src) return;
  var text = 'value' in src ? src.value : src.textContent.trim();
  var label = btn.textContent;
  function done() {
    btn.textContent = 'Copied!';
    setTimeout(function () { btn.textContent = label; }, 2000);
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done);
  } else if (src.select) {
    src.select();
    document.execCommand('copy');
    done();
  }
});

// Subscribe page: highlight an edition card when its box is ticked, and
// keep a click on a frequency pill from toggling the card's checkbox
// (the pill's label sits inside the card's label).
document.querySelectorAll('.edition-card').forEach(function (card) {
  var cb = card.querySelector('input[name="editions"]');
  if (cb) cb.addEventListener('change', function () { card.classList.toggle('checked', cb.checked); });
});
document.querySelectorAll('.freq-pill').forEach(function (pill) {
  pill.addEventListener('click', function (e) { e.stopPropagation(); });
});

// The daily action add-on sits inside the Artist card's label too, so its
// clicks must not toggle the card.
document.querySelectorAll('.daily-addon').forEach(function (el) {
  el.addEventListener('click', function (e) { e.stopPropagation(); });
});
// The reader's own time zone, so a morning email arrives in their morning.
document.querySelectorAll('[data-browser-timezone]').forEach(function (el) {
  try { el.value = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { /* left blank */ }
});

// An issue shown on a page: give the frame the height of the email inside it.
document.querySelectorAll('iframe[data-fit]').forEach(function (f) {
  function fit() {
    try { f.style.height = f.contentDocument.documentElement.scrollHeight + 'px'; } catch (e) { /* keeps its own scroll */ }
  }
  f.addEventListener('load', fit);
  window.addEventListener('resize', fit);
  if (f.contentDocument && f.contentDocument.readyState === 'complete') fit();
});
