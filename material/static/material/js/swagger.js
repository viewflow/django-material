// The script stays in the head across boosted visits. Each page owns one viewer.
customElements.define('mf-swagger', class extends HTMLElement {
  connectedCallback() {
    if (this.controller) return;
    const error = this.querySelector('[role="alert"]');
    if (!window.SwaggerUIBundle) {
      error.hidden = false;
      return;
    }
    const schema = new URL(this.dataset.schema, document.baseURI);
    const api = new URL(this.dataset.apiRoot || schema.href, document.baseURI);
    // Django routes often end in a slash. Both /api/schema/ and /api/schema.json
    // describe endpoints under /api/ unless the application specifies a root.
    const root = this.dataset.apiRoot
      ? api.pathname.replace(/\/?$/, '/')
      : schema.pathname.replace(/[^/]+\/?$/, '');
    const token = this.querySelector('[name="csrfmiddlewaretoken"]').value;
    const controller = this.controller = new AbortController();
    // Swagger's stylesheet keys its dark palette off the html element.
    const classes = document.documentElement.classList;
    const theme = () => classes.toggle('dark-mode', classes.contains('dark'));
    if (!classes.contains('dark-mode')) {
      this.observer = new MutationObserver(theme);
      this.observer.observe(document.documentElement, {attributeFilter: ['class']});
      theme();
    }
    SwaggerUIBundle({
      domNode: this.querySelector('[data-viewer]'),
      url: schema.href,
      validatorUrl: null,
      queryConfigEnabled: false,
      showMutatedRequest: false,
      syntaxHighlight: false,
      requestInterceptor(request) {
        const target = new URL(request.url, document.baseURI);
        request.signal = request.signal
          ? AbortSignal.any([controller.signal, request.signal])
          : controller.signal;
        request.credentials = 'same-origin';
        const safe = /^(GET|HEAD|OPTIONS|TRACE)$/i.test(request.method || 'GET');
        if (!safe && !request.loadSpec &&
            schema.origin === location.origin && api.origin === location.origin &&
            target.origin === location.origin && target.pathname.startsWith(root)) {
          // Do not forward a session token through a redirect or display it in curl.
          request.redirect = 'error';
          request.headers = {...request.headers, 'X-CSRFToken': token};
        }
        return request;
      },
      responseInterceptor(response) {
        if (response.url === schema.href) error.hidden = response.ok;
        return response;
      },
    });
  }

  disconnectedCallback() {
    if (this.observer) {
      this.observer.disconnect();
      this.observer = null;
      document.documentElement.classList.remove('dark-mode');
    }
    this.controller?.abort();
    this.controller = null;
  }
});
