// Registers the service worker. A file of its own (not inline in index.html) so the page's content
// security policy can forbid inline scripts altogether.
if ('serviceWorker' in navigator && location.protocol === 'https:') {
  addEventListener('load', () => navigator.serviceWorker.register('/sw.js?v=__V__'));
  // When an updated service worker takes control, reload once so the new shell shows immediately.
  let reloaded = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (navigator.serviceWorker.controller && !reloaded) { reloaded = true; location.reload(); }
  });
}
