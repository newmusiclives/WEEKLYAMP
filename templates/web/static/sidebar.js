// Admin sidebar behaviour. Loaded by base.html right after <aside>, so the
// scroll position is restored before first paint (no flash to the top).
// Lives in a file, not inline, because the CSP blocks inline scripts.
(function() {
    var SCROLL_KEY = 'sidebarScrollTop';
    var btn = document.getElementById('hamburger');
    var sidebar = document.getElementById('sidebar');
    var overlay = document.getElementById('sidebar-overlay');
    if (!sidebar) return;

    // A page that doesn't mark its own menu item (a sub-page such as
    // /admin/2fa/enroll) lights up the item whose address it starts with.
    if (!sidebar.querySelector('nav a.active')) {
        var here = location.pathname.replace(/\/+$/, ''), best = null, len = 0;
        sidebar.querySelectorAll('nav a[href^="/"]').forEach(function(a) {
            var p = a.getAttribute('href').replace(/\/+$/, '');
            if (p && p !== '/logout' && (here === p || here.indexOf(p + '/') === 0) && p.length > len) { best = a; len = p.length; }
        });
        if (best) best.classList.add('active');
    }

    try {
        var saved = sessionStorage.getItem(SCROLL_KEY);
        if (saved !== null) sidebar.scrollTop = parseInt(saved, 10) || 0;
    } catch (e) { /* storage blocked: fail silent */ }

    function saveScroll() {
        try { sessionStorage.setItem(SCROLL_KEY, sidebar.scrollTop); } catch (e) {}
    }
    function toggle() {
        sidebar.classList.toggle('open');
        overlay.classList.toggle('open');
        btn.classList.toggle('active');
    }
    function close() {
        sidebar.classList.remove('open');
        overlay.classList.remove('open');
        btn.classList.remove('active');
    }

    if (btn) btn.addEventListener('click', toggle);
    if (overlay) overlay.addEventListener('click', close);
    sidebar.addEventListener('scroll', saveScroll);
    sidebar.querySelectorAll('nav a').forEach(function(a) {
        a.addEventListener('click', function() {
            saveScroll();   // capture the final position before navigating
            close();        // on mobile, shut the drawer
        });
    });
})();
