// Keep the ordinary project links available when scripts are unavailable.
(() => {
  const bar = document.querySelector('.lab-bar');
  const nav = bar?.querySelector('nav');
  if (window !== window.top || !nav || bar.querySelector('.lab-menu')) return;
  const compact = matchMedia('(max-width: 52rem)');
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'lab-menu';
  toggle.append(document.createElement('span'), document.createElement('span'));
  if (!nav.id) nav.id = 'lab-links';
  toggle.setAttribute('aria-controls', nav.id);

  function setOpen(open) {
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
    if (!open) nav.scrollTop = 0;
  }
  const isOpen = () => toggle.getAttribute('aria-expanded') === 'true';
  setOpen(false);
  nav.before(toggle);
  toggle.addEventListener('click', () => setOpen(!isOpen()));
  nav.addEventListener('click', event => {
    if (event.target.closest('a')) setOpen(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && isOpen()) {
      setOpen(false);
      toggle.focus({ preventScroll: true });
    }
  });
  function dismissOutside(event) {
    if (isOpen() && !nav.contains(event.target) && !toggle.contains(event.target)) setOpen(false);
  }
  document.addEventListener('pointerdown', dismissOutside);
  document.addEventListener('focusin', dismissOutside);
  compact.addEventListener('change', () => {
    if (!compact.matches) setOpen(false);
    else if (nav.contains(document.activeElement)) toggle.focus();
  });
  window.addEventListener('pageshow', () => setOpen(false));
})();
