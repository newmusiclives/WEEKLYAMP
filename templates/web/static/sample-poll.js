// Polls on the sample issues (/sample/...). The security policy blocks inline
// script, so the old onclick buttons did nothing. A sample has no readers and
// keeps no answers, so this shows which option you picked and says so: no
// made-up vote counts.
(function () {
    function color(btn) {
        var box = btn.closest('[data-poll-color]');
        return box ? box.getAttribute('data-poll-color') : '#1F5E3D';
    }
    document.addEventListener('mouseover', function (e) {
        var b = e.target.closest('[data-sample-poll]');
        if (b && !b.disabled) b.style.borderColor = color(b);
    });
    document.addEventListener('mouseout', function (e) {
        var b = e.target.closest('[data-sample-poll]');
        if (b && !b.disabled && !b.classList.contains('picked')) b.style.borderColor = '#e5e7eb';
    });
    document.addEventListener('click', function (e) {
        var b = e.target.closest('[data-sample-poll]');
        if (!b) return;
        var id = b.getAttribute('data-sample-poll');
        var box = document.getElementById('poll-' + id + '-options');
        if (!box) return;
        box.querySelectorAll('[data-sample-poll]').forEach(function (o) {
            var on = o === b;
            o.disabled = true;
            o.style.cursor = 'default';
            o.classList.toggle('picked', on);
            o.style.borderColor = on ? color(b) : '#e5e7eb';
            o.style.fontWeight = on ? '700' : '400';
            o.style.opacity = on ? '1' : '.6';
            if (on) o.innerHTML += ' &#10004;';
        });
        var note = document.getElementById('poll-' + id + '-results');
        if (note) {
            note.textContent = 'Thanks. This is a sample issue, so answers aren\u2019t counted here. In a real issue the results run in the next one.';
            note.style.display = 'block';
            note.style.fontSize = '13px';
            note.style.color = '#666';
        }
    });
})();
