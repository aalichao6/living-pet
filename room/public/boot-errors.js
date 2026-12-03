
  window.__homeErrors = [];
  function __homeErr(msg) {
    window.__homeErrors.push(String(msg));
    var el = document.getElementById('loading');
    if (!el) return;
    var box = document.getElementById('bootErr');
    if (!box) {
      box = document.createElement('pre');
      box.id = 'bootErr';
      box.style.cssText = 'position:fixed;left:16px;right:16px;bottom:16px;max-height:42vh;overflow:auto;background:rgba(60,10,20,.92);color:#ffd7dd;font:12px/1.5 monospace;padding:12px;border-radius:10px;z-index:99;white-space:pre-wrap';
      document.body.appendChild(box);
    }
    box.textContent = window.__homeErrors.slice(-6).join('\n');
    el.classList.remove('hide');
  }
  addEventListener('error', function (e) { __homeErr('ERROR: ' + (e.error && e.error.stack || e.message || e.error)); });
  addEventListener('unhandledrejection', function (e) { __homeErr('REJECT: ' + (e.reason && (e.reason.stack || e.reason.message) || e.reason)); });
