/* The panel "Branding": the choice goes into a cookie, and the page gets its new look from the server */
(() => {
  const save = (name, value) => { document.cookie = `${name}=${value}; path=/; max-age=31536000; samesite=lax`; };
  const all = (selector, page = document) => [...page.querySelectorAll(selector)];

  // Not a `style` in the template, the Content Security Policy forbids it
  const paint = () => {
    all('.demo-colors [name=colors]:not([hidden])').forEach(({value, style}) => {
      const [first = '#415f91', second = first] = value.match(/#\w+/g) ?? [];
      style.background = `linear-gradient(90deg, ${first} 50%, ${second} 50%)`;
    });
    all('.demo-colors [name=own]').forEach((own) => own.parentElement.style.setProperty('--own', own.value));
  };
  paint();
  addEventListener('htmx:after:swap', paint);

  let turn = 0;
  const repaint = async () => {
    const mine = turn += 1;
    save('branding', new URLSearchParams(new FormData(document.querySelector('.demo-brand form'))));
    const response = await fetch(location.href);
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    if (mine !== turn) return; // The visitor has chosen again

    document.title = page.title;
    document.head.querySelector('[name=mf-colors]')?.remove();
    document.head.querySelector('script[data-track]').before(...all('[name=mf-colors]', page));
    dispatchEvent(new Event('storage')); // The page looks at its settings again
    document.body.toggleAttribute('data-brand', false);
    if (page.body.dataset.brand) document.body.dataset.brand = page.body.dataset.brand;
    ['.mf-brand', '.demo-brand code'].forEach((selector) => {
      const fresh = all(selector, page);
      all(selector).forEach((node, index) => fresh[index] && node.replaceWith(fresh[index]));
    });
    const [fab] = all('material-fab', page);
    all('material-fab').forEach((node) => { node.variant = fab?.getAttribute('variant') ?? 'primary-container'; });
  };

  let timer;
  ['input', 'selectedChange'].forEach((type) => addEventListener(type, ({target}) => {
    if (!target.closest('.demo-brand')) return;
    if (target.type === 'color') {
      target.name = 'own';
      Object.assign(target.nextElementSibling, {value: target.value, checked: true});
      paint();
    }
    // A colour under the pointer changes many times a second
    clearTimeout(timer);
    timer = setTimeout(repaint, 100);
  }));

  addEventListener('click', async ({target}) => {
    // The visitor's colour is there already: take it again, and it can be changed
    if (target.name === 'own') target.dispatchEvent(new Event('input', {bubbles: true}));
    if (target.closest?.('[data-brand-panel]')) {
      const panel = document.querySelector('.demo-brand');
      panel.hidden = !panel.hidden;
      save('brand_panel', panel.hidden ? 'hidden' : 'open');
      if (!panel.hidden) panel.querySelector(':checked')?.focus();
    }
    if (target.closest?.('.demo-brand-copy')) {
      await navigator.clipboard.writeText(document.querySelector('.demo-brand code').textContent);
      document.querySelector('material-snackbar-host').enqueue('Copied');
    }
  });
})();
