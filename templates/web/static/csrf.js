// CSRF: the server checks the _csrf cookie against a token sent with every admin change.
function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)_csrf=([^;]*)/);
    return match ? match[1] : '';
}

// htmx requests carry it as a header
document.addEventListener('htmx:configRequest', function(event) {
    if (csrfToken()) event.detail.headers['X-CSRF-Token'] = csrfToken();
});

// Ordinary forms carry it as a field. Only forms that post back to this site get it.
document.addEventListener('submit', function(event) {
    var form = event.target;
    if ((form.getAttribute('method') || '').toLowerCase() !== 'post' || !csrfToken()) return;
    if (new URL(form.getAttribute('action') || '', location.href).origin !== location.origin) return;
    var field = form.querySelector('input[name="csrf_token"]');
    if (!field) {
        field = document.createElement('input');
        field.type = 'hidden';
        field.name = 'csrf_token';
        form.appendChild(field);
    }
    field.value = csrfToken();
}, true);
