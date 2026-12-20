// Admin file uploads. The security check reads its token from a header for
// uploads, so forms marked data-upload are sent with fetch, then the page
// follows wherever the server sends it.
document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form.hasAttribute('data-upload')) return;
    event.preventDefault();
    var button = form.querySelector('button');
    if (button) { button.disabled = true; button.textContent = 'Uploading...'; }
    fetch(form.getAttribute('action') || location.pathname, {
        method: 'POST',
        body: new FormData(form),
        headers: { 'X-CSRF-Token': (typeof csrfToken === 'function') ? csrfToken() : '' },
        credentials: 'same-origin'
    }).then(function (response) {
        location.href = response.url || location.pathname;
    }).catch(function () {
        if (button) { button.disabled = false; button.textContent = 'Upload'; }
        alert('The upload did not go through. Try again.');
    });
});
