// Auto-submit: any <select> with class "auto-submit" submits its parent form on change
document.addEventListener('change', function(event) {
    if (event.target.matches('select.auto-submit')) {
        event.target.form.requestSubmit();
    }
});

// Toggle expand/collapse for post content cells
document.addEventListener('click', function(event) {
    var td = event.target.closest('.post-toggle');
    if (td) {
        td.classList.toggle('expanded');
    }
});

// Sidebar groups: open the one holding the current page, and remember
// which others the user opened or closed (localStorage, per browser).
document.addEventListener('DOMContentLoaded', function() {
    var KEY = 'sidebarGroups';
    var saved = {};
    try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
    document.querySelectorAll('.sidebar details.nav-group').forEach(function(g) {
        var name = g.dataset.group;
        if (g.querySelector('a.active') || saved[name]) g.open = true;
        g.addEventListener('toggle', function() {
            saved[name] = g.open;
            try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {}
        });
    });
});

// ---------------------------------------------------------------------
// Behaviours that used to be inline onclick/<script> in templates. The
// CSP blocks inline script, so they never ran; each is now opted into
// with a data- attribute.
// ---------------------------------------------------------------------

// Tabs: <button data-tab="name" data-tab-group="g"> shows #<prefix><name>
// (prefix from data-tab-prefix, default "panel-") and hides the group's others.
document.addEventListener('click', function(e) {
    var btn = e.target.closest('[data-tab]');
    if (!btn) return;
    var group = btn.getAttribute('data-tab-group') || '';
    var prefix = btn.getAttribute('data-tab-prefix') || 'panel-';
    document.querySelectorAll('[data-tab][data-tab-group="' + group + '"]').forEach(function(b) {
        var panel = document.getElementById(prefix + b.getAttribute('data-tab'));
        var on = b === btn;
        if (panel) panel.style.display = on ? '' : 'none';
        b.classList.toggle('active', on);
        b.style.borderBottom = on ? '2px solid var(--accent)' : 'none';
        b.style.color = on ? 'inherit' : 'var(--text-dim)';
        b.style.fontWeight = on ? '600' : '400';
    });
});

// <textarea data-select-on-click>: click selects all (embed codes).
document.addEventListener('click', function(e) {
    var t = e.target.closest('[data-select-on-click]');
    if (t && t.select) t.select();
});

// <div data-toggle-next>: click shows/hides the next element (trivia list).
document.addEventListener('click', function(e) {
    var t = e.target.closest('[data-toggle-next]');
    if (t && t.nextElementSibling) t.nextElementSibling.classList.toggle('hidden');
});

// <button data-dismiss-card>: removes the enclosing .card.
document.addEventListener('click', function(e) {
    var t = e.target.closest('[data-dismiss-card]');
    if (!t) return;
    var card = t.closest('.card');
    if (card) card.remove();
});

// <button data-confirm="Are you sure?">: asks before submitting.
document.addEventListener('click', function(e) {
    var t = e.target.closest('[data-confirm]');
    if (t && !window.confirm(t.getAttribute('data-confirm'))) e.preventDefault();
});

// <select data-fill-subject="#id">: copies the chosen option's data-title
// into that input (resend campaigns).
document.addEventListener('change', function(e) {
    var sel = e.target.closest('select[data-fill-subject]');
    if (!sel) return;
    var opt = sel.options[sel.selectedIndex];
    var out = document.querySelector(sel.getAttribute('data-fill-subject'));
    if (out) out.value = (opt && opt.getAttribute('data-title')) || '';
});

// Resend campaigns: show a non-openers row once htmx has filled it.
document.addEventListener('htmx:afterSwap', function(evt) {
    var target = evt.detail && evt.detail.target;
    if (target && target.id && target.id.indexOf('non-openers-') === 0) {
        var row = document.getElementById('non-openers-row-' + target.id.replace('non-openers-', ''));
        if (row) row.style.display = '';
    }
});

// <input data-count="#id">: live character count into that element (publish preheader).
document.addEventListener('input', function(e) {
    var inp = e.target.closest('[data-count]');
    if (!inp) return;
    var out = document.querySelector(inp.getAttribute('data-count'));
    if (out) out.textContent = inp.value.length;
});
document.addEventListener('DOMContentLoaded', function() {
    document.querySelectorAll('[data-count]').forEach(function(inp) {
        var out = document.querySelector(inp.getAttribute('data-count'));
        if (out) out.textContent = inp.value.length;
    });
});
