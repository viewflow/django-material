/* The panel "Branding": the choice goes into a cookie, and the page gets its new look from the server */
(() => {
  const save = (name, value) => { document.cookie = `${name}=${value}; path=/; max-age=31536000; samesite=lax`; };
  const all = (selector, page = document) => [...page.querySelectorAll(selector)];

  ['materialSheetOpen', 'materialSheetClose'].forEach((type) => addEventListener(type, ({target}) => {
    if (target.id === 'branding') save('brand_panel', target.open ? 'open' : 'hidden');
  }));

  let turn = 0;
  const repaint = async (form, mine) => {
    if (!form.isConnected) return;
    const response = await fetch(location.href);
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    if (mine !== turn || !form.isConnected) return;

    document.title = page.title;
    document.head.querySelector('[name=mf-colors]')?.remove();
    document.head.querySelector('script[data-track]').before(...all('[name=mf-colors]', page));
    dispatchEvent(new Event('storage')); // The page looks at its settings again
    document.body.toggleAttribute('data-brand', false);
    if (page.body.dataset.brand) document.body.dataset.brand = page.body.dataset.brand;
    ['link[rel="icon"]', '.mf-brand', '.demo-brand code'].forEach((selector) => {
      const fresh = all(selector, page);
      all(selector).forEach((node, index) => fresh[index] && node.replaceWith(fresh[index]));
    });
    const [fab] = all('material-fab', page);
    all('material-fab').forEach((node) => { node.variant = fab?.getAttribute('variant') ?? 'primary-container'; });
  };

  let timer;
  addEventListener('input', ({target}) => {
    const form = target.closest('.demo-brand form');
    if (!form) return;
    // Only the colour well submits a value, so partial hex edits never reach the theme.
    const hex = form.querySelector('.demo-hex');
    if (target.type === 'color') {
      hex.value = target.value;
      hex.error = false;
    } else if (target === hex) {
      const match = hex.value.trim().match(/^#?([0-9a-f]{6})$/i);
      hex.error = !match;
      if (!match) return;
      form.elements.own.value = '#' + match[1];
    }
    save('branding', new URLSearchParams(new FormData(form)));
    // A colour under the pointer changes many times a second
    clearTimeout(timer);
    timer = setTimeout(repaint, 100, form, ++turn);
  });

  addEventListener('click', async ({target}) => {
    if (target.closest?.('.demo-brand-copy')) {
      await navigator.clipboard.writeText(document.querySelector('.demo-brand code').textContent);
      document.querySelector('material-snackbar-host').enqueue('Copied');
    }
  });
})();
