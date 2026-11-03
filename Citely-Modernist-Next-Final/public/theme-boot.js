// Sets light or dark mode before the page paints. A file of its own (not inline in the page) so the
// page's Content-Security-Policy can refuse every inline script. Loaded at the start of the head, and again
// at the start of the body, where the body exists to be given the mode too.
try {
  var root = document.documentElement;
  if (!root.dataset.mode) {
    root.dataset.mode = localStorage.getItem('citely-modernist-mode') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  }
} catch (e) { /* storage blocked: the page's own default applies */ }
if (document.body) document.body.dataset.mode = document.documentElement.dataset.mode;
