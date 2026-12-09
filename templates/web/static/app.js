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
