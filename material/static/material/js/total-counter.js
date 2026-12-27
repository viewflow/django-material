// Share one observer per form, even when each row has its own counter.
const forms = new WeakMap();

const watch = (form) => {
  const counters = new Set();
  const update = () => {
    // Row totals must be ready before a parent sums them.
    [...counters].sort((a, b) => b.depth - a.depth).forEach((counter) => counter.calculate());
  };

  // A field may add its submission input after the row itself is connected.
  const observer = new MutationObserver(update);
  observer.observe(form, {subtree: true, childList: true});
  form.addEventListener('input', update);
  form.addEventListener('valueChange', update);
  customElements.whenDefined('material-textfield').then(update);

  return {
    counters,
    disconnect() {
      observer.disconnect();
      form.removeEventListener('input', update);
      form.removeEventListener('valueChange', update);
      forms.delete(form);
    },
  };
};

class TotalCounter extends HTMLElement {
  connectedCallback() {
    this.form = this.closest('form');
    if (!this.form) return;
    if (!forms.has(this.form)) forms.set(this.form, watch(this.form));
    forms.get(this.form).counters.add(this);
  }

  disconnectedCallback() {
    const group = forms.get(this.form);
    if (!group) return;
    group.counters.delete(this);
    if (!group.counters.size) group.disconnect();
  }

  get prefix() {
    const name = this.firstElementChild?.getAttribute('name') ?? '';
    return name.slice(0, name.lastIndexOf('-') + 1);
  }

  get depth() {
    return this.prefix.split('-').length;
  }

  /** `a*b+c` of the form, `sum(items.price*items.quantity)` of a formset. */
  calculate() {
    const field = this.firstElementChild;
    if (!field) return;
    const {elements} = this.form;
    const read = (name) => Number(elements.namedItem(name)?.value) || 0;
    const count = (expression, prefix) => expression.split('+').reduce(
      (sum, part) => sum + part.split('*').reduce((product, name) => {
        const term = name.trim();
        return product * (Number.isNaN(Number(term)) ? read(prefix + term) : Number(term));
      }, 1), 0);

    const expression = this.getAttribute('expression') ?? '';
    const ofForms = /^\s*sum\((.+)\)\s*$/.exec(expression)?.[1];
    let result = 0;
    if (ofForms) {
      const name = ofForms.trim().split('.')[0];
      const formset = `${this.prefix}formset-${name}-`;
      const row = ofForms.replaceAll(`${name}.`, '');
      const total = read(`${formset}TOTAL_FORMS`);
      for (let index = 0; index < total; index += 1) {
        const prefix = `${formset}${index}-`;
        if (!elements.namedItem(`${prefix}DELETE`)?.checked) result += count(row, prefix);
      }
    } else {
      result = count(expression, this.prefix);
    }
    const digits = this.getAttribute('round');
    field.value = digits ? result.toFixed(digits) : String(Number(result.toFixed(10)));
  }
}

customElements.define('mf-total-counter', TotalCounter);
