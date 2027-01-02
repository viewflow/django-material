/*
 * Shared form behaviour, then the Material page, its lists and htmx.
 * Written by hand, no build step. The page loads it in <head> before htmx and
 * the components.
 */
(() => {
  const gettext = (text) => (window.gettext ? window.gettext(text) : text);

  const nextFrame = (callback) => requestAnimationFrame(() => requestAnimationFrame(callback));

  /** The first of the fields that takes the focus. */
  const focusFirst = (selector, root = document) => [...root.querySelectorAll(selector)].some((field) => {
    field.focus();
    return field.matches(':focus-within');
  });

  addEventListener('materialTabSelect', ({target, detail}) => {
    if (!target.matches('material-tabs.mf-tabs')) return;
    for (const tab of target.children) {
      document.getElementById(tab.panel).hidden = tab.value !== detail.value;
    }
  });

  // The browser reports every invalid field before focusing the first one.
  // Keep that field's tab visible even if another tab has errors too.
  const validatingTabs = new WeakSet();
  addEventListener('invalid', (event) => {
    for (let parent = event.target.parentElement; parent; parent = parent.parentElement) {
      if (parent.matches('.mf-tabs ~ [role=tabpanel]')) {
        const tabs = parent.parentElement.firstElementChild;
        if (validatingTabs.has(tabs)) {
          if (parent.hidden) event.preventDefault();
          continue;
        }
        validatingTabs.add(tabs);
        setTimeout(() => validatingTabs.delete(tabs), 0);
        if (parent.hidden) {
          const tab = [...tabs.children].find((item) => item.panel === parent.id);
          tab?.shadowRoot?.querySelector('[role=tab]')?.click();
        }
      }
      if (!parent.matches('details.mf-fieldset:not([open])')) continue;
      parent.dataset.reveal = '';
      parent.open = true;
      nextFrame(() => delete parent.dataset.reveal);
    }
  }, true);

  /** The page the form came from, a wrong form is shown at another address. */
  const formUrl = (form, params) => {
    const url = new URL(form.getAttribute('action') || location.href, location.href);
    url.search = new URLSearchParams(params);
    return url;
  };

  // Django interprets a wall time in the active zone. Leave the input alone
  // and explain the difference in the field's accessible supporting text.
  const timeZoneHint = (zone) => {
    if (/^[+-]/.test(zone)) return gettext('Time zone') + ' UTC' + zone;
    try {
      const active = new Intl.DateTimeFormat('en', {timeZone: zone});
      if (active.resolvedOptions().timeZone === Intl.DateTimeFormat().resolvedOptions().timeZone) return '';
    } catch {
      // Older browsers may not know a new IANA name. Still show Django's zone.
    }
    return gettext('Time zone') + ' ' + zone;
  };
  const prepareTimeZones = (root, hints = new Map()) => {
    root.querySelectorAll(':is(material-datetime-field, material-time-field)[data-time-zone]').forEach((field) => {
      const zone = field.dataset.timeZone;
      if (!hints.has(zone)) hints.set(zone, timeZoneHint(zone));
      const hint = hints.get(zone);
      if (!hint) return;
      for (const attr of ['help-text', 'error-text']) {
        if (attr === 'error-text' && !field.hasAttribute('error')) continue;
        const text = field.getAttribute(attr);
        if (!text?.includes(zone)) field.setAttribute(attr, text ? text + ' · ' + hint : hint);
      }
    });
    root.querySelectorAll('template').forEach((template) => prepareTimeZones(template.content, hints));
  };

  /* ---------- Forms ---------- */

  // Keep duration components as strings, including fractional seconds.
  addEventListener('input', ({target}) => {
    if (!target.matches?.('.mf-duration > material-textfield')) return;
    const pattern = target.inputMode === 'decimal' ? /^\d+([.,]\d{1,6})?$/ : /^\d+$/;
    const invalid = target.value && !pattern.test(target.value);
    target.setCustomValidity(invalid ? target.closest('[data-duration]').dataset.invalid : '');
  });

  addEventListener('formdata', ({target, formData}) => {
    target.querySelectorAll('.mf-group[data-duration]').forEach(group => {
      const name = group.dataset.duration;
      const parts = formData.getAll(name);
      if (parts.length !== 4) return;
      const [days, hours, minutes, seconds] = parts.map(value => value || '0');
      const sign = group.querySelector('material-checkbox').checked ? '-' : '';
      const iso = `${sign}P${days}DT${hours}H${minutes}M${seconds.replace(',', '.')}S`;
      formData.set(name, parts.some(Boolean) ? iso : '');
    });
  });

  // The filter edits several values, django-filter reads one CSV parameter.
  addEventListener('formdata', ({target, formData}) => {
    target.querySelectorAll(':is(.mf-group, material-select)[data-csv]').forEach(({dataset: {csv}}) => {
      if (formData.has(csv)) formData.set(csv, formData.getAll(csv).filter(Boolean).join(','));
    });
  });

  // A CSV range is either empty or complete. RangeFilter allows open ends.
  const requirePair = ({target}) => {
    const pair = target.closest?.('[data-csv] > .mf-filter-pair');
    if (!pair) return;
    const inputs = [...pair.querySelectorAll('[name]')];
    const required = pair.parentElement.hasAttribute('data-required') || inputs.some(input => input.value !== '');
    inputs.forEach(input => { input.required = required; });
  };
  addEventListener('input', requirePair);
  addEventListener('change', requirePair);

  addEventListener('click', (event) => {
    const button = event.target.closest?.('[data-filter-values] > material-button, .mf-filter-value > material-icon-button');
    if (!button) return;
    const group = button.closest('fieldset');
    const template = group.querySelector('template');
    const row = button.closest('.mf-filter-value');
    let focus;
    if (!row) {
      template.before(template.content.cloneNode(true));
      focus = template.previousElementSibling;
    } else if (button.icon === 'arrow_upward') {
      row.previousElementSibling.before(row);
      focus = row;
    } else {
      focus = row.nextElementSibling === template ? row.previousElementSibling : row.nextElementSibling;
      row.remove();
    }
    group.querySelectorAll('.mf-filter-value').forEach((item, index, rows) => {
      const field = item.firstElementChild;
      if (field.matches('material-select')) field.clearable = rows.length === 1;
      field.label = field.getAttribute('label').replace(/\d+$/, index + 1);
      if (group.id) field.id = `${group.id}_${index + 1}`;
      item.querySelectorAll('material-icon-button').forEach(action => {
        action.setAttribute('aria-label', action.getAttribute('aria-label').replace(/\d+$/, index + 1));
      });
    });
    nextFrame(() => focus.firstElementChild?.focus());
  });

  addEventListener('click', ({target, detail}) => {
    const remove = target.closest?.('.mf-formset-row material-icon-button[data-remove]');
    if (remove) changeFormset(remove, toggleRemoval);
    const handle = target.closest?.('.mf-formset-row material-icon-button[data-order]');
    // A pointer release can fire a click even after Escape cancelled a drag.
    if (handle && (!detail || !handle.mfDragged)) orderMenu(handle);
    const button = target.closest?.('material-button');
    if (!button) return;
    if ('novalidate' in button.dataset) button.closest('form').noValidate = true;
    if (button.parentElement.matches('.mf-fieldset[data-formset]')) changeFormset(button, addForm);
  });

  // Animate the old and new layouts without leaving a discarded row in the form.
  const changeFormset = (button, change) => {
    const formset = button.closest('.mf-fieldset[data-formset]');
    const scope = formset.form?.startViewTransition ? formset.form : document;
    const update = () => {
      // A preceding click may have removed the row or reached the row limit.
      if (button.isConnected && !button.disabled) change(formset, button);
    };
    if (!scope.startViewTransition || !CSS.supports('view-transition-name: match-element')
        || matchMedia('(prefers-reduced-motion: reduce)').matches) return update();
    // A second transition can skip the first animation. Both updates still run.
    scope.startViewTransition({types: ['mf-formset'], update}).ready.catch(() => {});
  };

  const managementField = (formset, name) => formset.elements.namedItem(`${formset.dataset.formset}-${name}`);

  const formRows = (formset) => Array.from(formset.querySelector('.mf-forms').children,
    (child) => child.matches('material-card') ? child.firstElementChild : child);

  // In a table the controls live in cells. Never select a nested formset's controls.
  const rowControl = (row, selector) => row.querySelector(`:scope > ${selector}, :scope > .mf-control > ${selector}`);
  const rowDeletion = (row) => rowControl(row, 'input[type=checkbox]');

  // A deleted row must skip validation, but keep its values for Undo if
  // another row fails on the server. Preserve repeated names and files.
  const rowValues = (fields) => {
    const data = new FormData(fields.closest('form'));
    const values = new Map();
    fields.querySelectorAll('[name]:not([disabled])').forEach((field) => {
      // Django's hidden fields (IDs, management counts) stay enabled.
      if (field.closest('[hidden]:not([role=tabpanel])')) return;
      const name = field.getAttribute('name');
      values.set(field, data.getAll(name));
      data.delete(name);
    });
    return values;
  };

  addEventListener('formdata', ({target, formData}) => {
    target.querySelectorAll('.mf-formset-row[data-deleted]').forEach((row) => {
      row.mfValues.forEach((values, field) => {
        values.forEach((value) => formData.append(field.getAttribute('name'), value));
      });
    });
  });

  const markDeleted = (row, deleted) => {
    if (row.hasAttribute('data-deleted') === deleted) return;
    if (deleted) row.mfValues = rowValues(row);
    row.toggleAttribute('data-deleted', deleted);
    for (const fields of row.querySelectorAll(':scope > .mf-form, :scope > [data-column]')) fields.inert = deleted;
    for (const field of row.mfValues.keys()) field.toggleAttribute('disabled', deleted);
    if (!deleted) delete row.mfValues;
  };

  const updateFormset = (formset) => {
    const rows = formRows(formset);
    const label = formset.querySelector(':scope > legend')?.textContent ?? '';
    const active = rows.filter((row) => !rowDeletion(row)?.checked).length;
    const atMin = active <= Number(managementField(formset, 'MIN_NUM_FORMS').value);
    const atMax = active >= Number(managementField(formset, 'MAX_NUM_FORMS').value);
    managementField(formset, 'TOTAL_FORMS').value = rows.length;
    const add = formset.querySelector(':scope > material-button');
    if (add) add.disabled = atMax;
    rows.forEach((row, index) => {
      row.ariaLabel = `${label} ${index + 1}`.trim();
      // A screen reader can list fields outside the context of their group.
      row.querySelectorAll('[name][label], [data-row-label]').forEach((field) => {
        if (field.closest('.mf-formset-row') !== row) return;
        if (!field.dataset.rowLabel && field.ariaLabel && field.ariaLabel !== field.mfRowLabel) return;
        const column = field.dataset.rowLabel || field.getAttribute('label');
        field.mfRowLabel = `${column} ${index + 1}`;
        field.setAttribute('aria-label', field.mfRowLabel);
      });
      const handle = rowControl(row, '[data-order]');
      const edit = rowControl(row, '[data-edit-row]');
      const checkbox = rowDeletion(row);
      if (edit) {
        edit.setAttribute('aria-label', `${edit.dataset.editRow} ${row.ariaLabel}`);
        edit.hidden = Boolean(checkbox?.checked);
      }
      if (handle) {
        formset.elements.namedItem(handle.dataset.order).value = index + 1;
        handle.title = gettext('Drag handle');
        handle.setAttribute('aria-label', `${handle.title} ${row.ariaLabel}`);
        handle.disabled = checkbox?.checked || active < 2;
      }
      if (!checkbox) return;
      const button = checkbox.nextElementSibling;
      const deleted = checkbox.checked;
      button.disabled = deleted ? atMax : atMin;
      button.setAttribute('icon', deleted ? 'undo' : 'close');
      button.title = deleted ? gettext('Undo') : gettext('Remove');
      button.setAttribute('aria-label', `${button.title} ${row.ariaLabel}`);
      markDeleted(row, deleted);
    });
  };

  // Keep the live controls (including files) and change only references to
  // the row prefix, including those in a nested formset's empty template.
  const rowReferences = new Set([
    'name', 'id', 'for', 'panel', 'aria-describedby', 'aria-labelledby', 'data-formset', 'data-depends-on',
    'data-slug-from', 'data-order', 'data-duration', 'data-csv', 'src',
  ]);

  const renameForm = (row, from, to) => {
    for (const field of row.querySelectorAll('*')) {
      if (field.matches('template')) renameForm(field.content, from, to);
      for (const attr of field.attributes) {
        if (rowReferences.has(attr.name) && attr.value.includes(from)) attr.value = attr.value.replaceAll(from, to);
      }
    }
  };

  const isEmptyForm = (row) => [...rowValues(row).values()].flat().every(
    (value) => value instanceof File ? !value.name : !value);

  // The focus can stay on the button, so a screen reader wouldn't say what it
  // has done. Emptied first: the next row can get the same number. Later than
  // the focus: VoiceOver drops a message that comes together with it.
  const announceRow = (formset, text, label) => {
    const status = formset.querySelector(':scope > [role=status]');
    if (!status) return;
    status.textContent = '';
    setTimeout(() => { status.textContent = text.replace('%s', label); }, 500);
  };

  const toggleRemoval = (formset, button) => {
    const row = button.closest('.mf-formset-row');
    const label = row.ariaLabel;
    const rows = formRows(formset);
    const index = rows.indexOf(row);
    const checkbox = button.previousElementSibling;
    // Visual order can differ from Django's indices. Only compact prefixes
    // when physically discarding an extra, never when moving a row.
    const number = Number(checkbox.name.split('-').at(-2));
    const extra = number >= Number(managementField(formset, 'INITIAL_FORMS').value);
    if (!checkbox.checked && extra && isEmptyForm(row)) {
      row.closest('.mf-forms > *').remove();
      rows.splice(index, 1);
      const prefix = formset.dataset.formset;
      for (let i = number + 1; i <= rows.length; i++) {
        const field = formset.elements.namedItem(`${prefix}-${i}-DELETE`);
        renameForm(field.closest('.mf-formset-row'), `${prefix}-${i}-`, `${prefix}-${i - 1}-`);
      }
      updateFormset(formset);
      const next = rows[index] ?? rows[index - 1];
      const focus = next && rowControl(next, '[data-remove]:enabled');
      // The component has to draw the new number first: it is read with the focus.
      nextFrame(() => {
        if (document.activeElement === document.body) (focus ?? formset.querySelector(':scope > material-button'))?.focus();
      });
      announceRow(formset, gettext('Removed: %s'), label);
    } else {
      checkbox.checked = !checkbox.checked;
      updateFormset(formset);
      announceRow(formset, checkbox.checked ? gettext('Removed: %s') : gettext('Restored: %s'), label);
      checkbox.dispatchEvent(new Event('input', {bubbles: true}));
      checkbox.dispatchEvent(new Event('change', {bubbles: true}));
    }
  };

  const addForm = (formset) => {
    const prefix = formset.dataset.formset;
    const total = managementField(formset, 'TOTAL_FORMS');
    // A formset inside of the form keeps its own `__prefix__`.
    const forms = formset.querySelector('.mf-forms');
    const template = formset.querySelector(':scope > template');
    const source = forms.matches('tbody') ? template.content.querySelector('tbody') : template;
    const html = source.innerHTML.replaceAll(`${prefix}-__prefix__`, `${prefix}-${total.value}`);
    forms.insertAdjacentHTML('beforeend', html);
    updateFormset(formset);
    forms.lastElementChild.querySelectorAll('.mf-fieldset[data-formset]').forEach(updateFormset);
    const before = document.activeElement;
    nextFrame(() => {
      if (!formset.isConnected || document.activeElement !== before) return;
      focusFirst(':scope .mf-form *, :scope [data-column] *', forms.lastElementChild);
    });
  };

  /* ---------- Ordered formsets ---------- */

  // Move the live row (or its whole card), preserving files and nested forms.
  const moveForm = (handle, destination) => {
    if (!destination) return;
    const item = handle.closest('.mf-forms > *');
    const list = item.parentElement;
    const after = item.compareDocumentPosition(destination) & Node.DOCUMENT_POSITION_FOLLOWING;
    const before = after ? destination.nextElementSibling : destination;
    const positions = Array.from(list.children, (row) => [row, row.getBoundingClientRect()]);
    list.dataset.positioning = '';
    item.style.translate = '';
    if (list.moveBefore) list.moveBefore(item, before);
    else list.insertBefore(item, before);
    const formset = list.closest('.mf-fieldset[data-formset]');
    updateFormset(formset);
    // Start each row at its old screen position, then let the theme move it
    // to its new grid cell. This also works across lines of wrapped cards.
    const offsets = positions.map(([row, from]) => {
      const to = row.getBoundingClientRect();
      return [row, from.x - to.x, from.y - to.y];
    });
    handle.focus({preventScroll: true});
    handle.scrollIntoView({block: 'nearest'});
    for (const [row, x, y] of offsets) {
      if (x || y) row.style.translate = `${x}px ${y}px`;
    }
    list.getBoundingClientRect(); // Commit the offsets before enabling transitions.
    delete list.dataset.positioning;
    for (const [row] of offsets) row.style.translate = '';
    formset.querySelector(':scope > [role=status]').textContent =
      `${handle.closest('.mf-formset-row').ariaLabel} / ${list.children.length}`;
    formset.elements.namedItem(handle.dataset.order).dispatchEvent(new Event('change', {bubbles: true}));
  };

  const neighbor = (handle, direction) => {
    let item = handle.closest('.mf-forms > *');
    do {
      item = direction < 0 ? item.previousElementSibling : item.nextElementSibling;
    } while (item && item.querySelector('[data-order]')?.disabled);
    return item;
  };

  const orderMenu = (handle) => {
    const menu = document.createElement('material-menu');
    for (const direction of [-1, 1]) {
      const item = document.createElement('material-menu-item');
      item.textContent = direction < 0 ? gettext('Move up') : gettext('Move down');
      item.leadingIcon = direction < 0 ? 'arrow_upward' : 'arrow_downward';
      item.disabled = !neighbor(handle, direction);
      item.addEventListener('materialMenuSelect', () => moveForm(handle, neighbor(handle, direction)));
      menu.append(item);
    }
    showMenu(handle, menu);
  };

  const showMenu = (handle, menu) => {
    menu.setAttribute('aria-label', handle.ariaLabel);
    menu.addEventListener('materialMenuClose', () => {
      handle.setAttribute('aria-expanded', 'false');
      menu.remove();
    });
    document.body.append(menu);
    nextFrame(() => {
      if (!menu.isConnected) return;
      handle.setAttribute('aria-expanded', 'true');
      menu.show(handle);
    });
  };

  addEventListener('keydown', (event) => {
    const handle = event.target.closest?.('.mf-formset-row material-icon-button[data-order]');
    if (!handle || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    moveForm(handle, neighbor(handle, event.key === 'ArrowUp' ? -1 : 1));
  });

  addEventListener('pointerdown', (start) => {
    const handle = start.target.closest?.('.mf-formset-row material-icon-button[data-order]');
    if (!handle || handle.disabled || !start.isPrimary || start.button !== 0) return;
    handle.mfDragged = false;
    const item = handle.closest('.mf-forms > *');
    const list = item.parentElement;
    const items = Array.from(list.children);
    const origin = item.getBoundingClientRect();
    const scroll = scrollY;
    const drag = new AbortController();
    const options = {signal: drag.signal};
    let destination, frame;

    const highlight = (x, y) => {
      const bounds = list.getBoundingClientRect();
      const dx = Math.max(bounds.left - origin.left, Math.min(x - start.clientX, bounds.right - origin.right));
      const dy = y - start.clientY + scrollY - scroll;
      item.style.translate = `${dx}px ${dy}px`;
      // An input inside a shadow root can still receive pointer events during a drag.
      const hit = document.elementsFromPoint(x, y).find((element) => !item.contains(element));
      if (destination) delete destination.dataset.drop;
      destination = items.find((other) => other !== item && other.contains(hit)
        && !other.querySelector('[data-order]')?.disabled);
      if (destination) {
        const before = items.indexOf(destination) < items.indexOf(item);
        const horizontal = destination.offsetWidth < list.clientWidth;
        destination.dataset.drop = horizontal ? (before ? 'start' : 'end') : (before ? 'before' : 'after');
      }
      // A touch drag on a tall form may need to reach an offscreen card.
      if (x < bounds.left || x > bounds.right) return;
      const up = y < 96 && bounds.top < 72;
      const down = y > innerHeight - 48 && bounds.bottom > innerHeight;
      if (up || down) {
        scrollBy(0, up ? -12 : 12);
        frame = requestAnimationFrame(() => highlight(x, y));
      }
    };

    const finish = (drop) => {
      drag.abort();
      cancelAnimationFrame(frame);
      delete item.dataset.dragging;
      if (destination) delete destination.dataset.drop;
      if (drop && destination) moveForm(handle, destination);
      else item.style.translate = '';
    };
    addEventListener('pointermove', (event) => {
      if (event.pointerId !== start.pointerId) return;
      const {clientX: x, clientY: y} = event;
      if (!handle.mfDragged) {
        if (Math.hypot(x - start.clientX, y - start.clientY) < 5) return;
        handle.setPointerCapture(event.pointerId);
        handle.mfDragged = true;
        item.dataset.dragging = '';
      }
      cancelAnimationFrame(frame);
      highlight(x, y);
    }, options);
    addEventListener('pointerup', (event) => {
      if (event.pointerId === start.pointerId) finish(true);
    }, options);
    addEventListener('pointercancel', () => finish(false), options);
    addEventListener('blur', () => finish(false), options);
    addEventListener('keydown', (event) => {
      if (event.key === 'Escape') finish(false);
    }, options);
  });

  // Follow django.utils.text.slugify, then limit the suggestion in Unicode code points.
  const slugify = (text, unicode, maxLength) => {
    const normalized = unicode ? text.normalize('NFKC') : text.normalize('NFKD').replace(/[^\x00-\x7f]/g, '');
    const slug = normalized.toLowerCase().replace(/[^\p{L}\p{N}_\s-]/gu, '').replace(/[-\s]+/g, '-').replace(/^[-_]+/, '');
    return [...slug].slice(0, maxLength).join('').replace(/[-_]+$/, '');
  };

  const suggestSlug = ({target}) => {
    const name = target.getAttribute?.('name');
    if (!name) return;
    // A manual edit, even clearing the field, ends suggestions for this row.
    if (target.matches('material-textfield')) target.removeAttribute('data-slug-from');
    const form = target.closest('form');
    form?.querySelectorAll(`material-textfield[data-slug-from~="${CSS.escape(name)}"]`).forEach((field) => {
      if (field.disabled || field.readOnly) return;
      const values = field.dataset.slugFrom.split(' ').map((key) => form.elements.namedItem(key)?.value);
      field.value = slugify(values.join(' '), field.hasAttribute('data-slug-unicode'), field.maxLength);
    });
  };
  addEventListener('input', suggestSlug);
  addEventListener('change', suggestSlug);

  // The options of a dependent select come from the page itself.
  const loadOptions = async (field, value) => {
    // Clear the old selection immediately, even while new options are in flight.
    field.mfRequest = null;
    field.querySelectorAll(':scope > material-option, :scope > material-optgroup').forEach((option) => option.remove());
    field.value = '';
    field.dispatchEvent(new Event('change', {bubbles: true}));
    if (value === '') return;
    const request = field.mfRequest = fetch(formUrl(field.closest('form'), {_options: field.getAttribute('name'), value}));
    const response = await request.catch(() => null);
    const options = response?.ok ? await response.text() : '';
    if (field.mfRequest === request) field.insertAdjacentHTML('beforeend', options);
  };

  addEventListener('change', ({target}) => {
    const group = target.closest?.('.mf-group[aria-invalid="true"]');
    if (group) {
      group.removeAttribute('aria-invalid');
      group.querySelector(':scope > .mf-error')?.remove();
      const hint = group.querySelector(':scope > .mf-support');
      if (hint?.id) group.setAttribute('aria-describedby', hint.id);
      else group.removeAttribute('aria-describedby');
    }

    const name = target.getAttribute?.('name');
    if (!name) return;
    target.closest('form')?.querySelectorAll('material-select[data-depends-on]').forEach((field) => {
      if (field.dataset.dependsOn === name) loadOptions(field, target.value ?? '');
    });
  });

  addEventListener('dateSelect', ({target, detail}) => {
    const input = target.previousElementSibling;
    if (target.matches?.('material-calendar') && input?.type === 'hidden') input.value = detail.value;
  });

  // GeoDjango's own initializer runs once at page load. A map may also arrive
  // in a formset, a related form or a new page after an htmx swap.
  let mapId = 0;
  class GeometryField extends HTMLElement {
    connectedCallback() {
      if (this.widget || typeof MapWidget === 'undefined' || !window.ol) return;
      const target = this.firstElementChild;
      const input = this.querySelector('textarea');
      const clear = this.querySelector('[icon=delete]');
      const edit = this.querySelector('[icon=edit_note]');
      const text = this.querySelector('material-textarea');
      const [lat, lon] = this.querySelectorAll('material-number-field');
      let typing = false;
      // MapWidget looks these up by ID on every edit. Keep the IDs independent
      // of the row prefix, which can change when a sibling is removed.
      input.id = `mf-geometry-${++mapId}`;
      target.id = `${input.id}-map`;
      const changed = () => {
        if (clear) clear.disabled = !input.value;
        if (!typing) write();
        input.dispatchEvent(new Event('change', {bubbles: true}));
      };
      class FieldMap extends MapWidget {
        // Django toggles the drawing tools of every map in the document.
        enableDrawing() {
          this.interactions.draw.setActive(true);
          target.removeAttribute('data-full');
        }
        disableDrawing() {
          this.interactions.draw.setActive(false);
          target.setAttribute('data-full', '');
        }
        serializeFeatures() {
          super.serializeFeatures();
          changed();
        }
      }
      this.dataset.ready = '';
      const options = JSON.parse(this.dataset.options);
      const widget = this.widget = new FieldMap({...options, id: input.id, map_id: target.id});
      if (input.value && widget.featureCollection.getLength()) {
        // Leave room to grab vertices on the edge, including in a narrow card.
        const view = widget.map.getView();
        const geometry = widget.featureCollection.item(0).getGeometry();
        view.fit(geometry.getExtent(), {padding: [24, 24, 24, 24], minResolution: 1});
        if (geometry.getType() === 'Point' && options.default_zoom != null) view.setZoom(options.default_zoom);
      }
      // OpenLayers reads a collection as one feature. Editing it as such would
      // nest the original collection under a second GeometryCollection.
      const show = (geometry) => {
        const parts = options.geom_name === 'GeometryCollection' ? geometry.getGeometries() : [geometry];
        widget.ready = false;
        widget.featureCollection.clear();
        parts.forEach(part => widget.featureCollection.push(new ol.Feature(part)));
        widget.ready = true;
      };
      if (options.geom_name === 'GeometryCollection' && widget.featureCollection.getLength()) {
        show(widget.featureCollection.item(0).getGeometry());
      }

      // The same value in degrees, for the keyboard and for screen readers
      const format = new ol.format.GeoJSON();
      const view = widget.map.getView();
      const degrees = {dataProjection: 'EPSG:4326', featureProjection: view.getProjection()};
      const invalid = (error) => {
        text.error = error;
        text.setCustomValidity(error ? text.errorText : '');
      };
      const write = () => {
        const geometry = input.value ? format.readGeometry(input.value) : null;
        if (lat) {
          const point = geometry && ol.proj.toLonLat(geometry.getCoordinates(), view.getProjection());
          [lon, lat].forEach((field, i) => {
            field.required = field.error = false;
            field.value = point ? String(Number(point[i].toFixed(6))) : '';
          });
        } else if (text && !text.hidden) {
          text.value = geometry ? format.writeGeometry(geometry, {...degrees, decimals: 6}) : '';
          invalid(false);
        }
      };
      const read = (geometry) => {
        typing = true;
        widget.clearFeatures();
        if (geometry) {
          show(geometry);
          if (!widget.options.is_collection) widget.disableDrawing();
          if (lat) view.setCenter(geometry.getCoordinates());
          else view.fit(geometry.getExtent(), {padding: [24, 24, 24, 24], minResolution: 1});
          widget.serializeFeatures();
        } else changed();
        typing = false;
      };
      write();
      if (lat) this.addEventListener('valueChange', () => {
        const full = lat.value !== '' && lon.value !== '';
        lat.required = lon.required = !full && lat.value !== lon.value;
        read(full ? new ol.geom.Point(ol.proj.fromLonLat([Number(lon.value), Number(lat.value)], view.getProjection())) : null);
      });
      if (text) text.addEventListener('valueChange', () => {
        let geometry = null;
        if (text.value.trim()) {
          try {
            geometry = format.readGeometry(text.value, degrees);
          } catch { /* the check below tells about it */ }
          const fits = ['Geometry', geometry?.getType()].includes(options.geom_name);
          if (!geometry || !fits || !geometry.getExtent().every(Number.isFinite)) return invalid(true);
        }
        invalid(false);
        read(geometry);
      });
      if (edit) edit.onclick = () => {
        text.hidden = !text.hidden;
        edit.setAttribute('aria-expanded', String(!text.hidden));
        if (!text.hidden && !text.error) write();
      };
      if (!clear) {
        widget.interactions.modify.setActive(false);
        widget.disableDrawing();
        return;
      }
      for (const tool of target.querySelectorAll('.switch-type')) {
        tool.role = 'button';
        tool.tabIndex = 0;
        tool.title = tool.ariaLabel = [...tool.classList].find(name => name.startsWith('type-')).slice(5);
        tool.ariaPressed = String(tool.classList.contains('type-active'));
        tool.onclick = () => {
          for (const choice of target.querySelectorAll('.switch-type')) choice.ariaPressed = String(choice === tool);
        };
        tool.onkeydown = (event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            tool.click();
          }
        };
      }
      clear.onclick = () => {
        widget.clearFeatures();
        changed();
        target.focus();
      };
    }

    disconnectedCallback() {
      // Moving a formset row disconnects it only momentarily.
      queueMicrotask(() => {
        if (this.isConnected || !this.widget) return;
        this.widget.map.dispose();
        this.widget = null;
      });
    }
  }
  document.addEventListener('DOMContentLoaded', () => customElements.define('mf-geometry', GeometryField));

  // A host page keeps its theme, navigation, focus and submit behaviour.
  if (document.currentScript.hasAttribute('data-forms-only')) {
    document.addEventListener('DOMContentLoaded', () => {
      prepareTimeZones(document);
      document.querySelectorAll('.mf-fieldset[data-formset]').forEach(updateFormset);
    });
    return;
  }

  const root = document.documentElement;
  const {nonce} = document.currentScript;
  const wide = matchMedia('(min-width: 840px)');

  /* ---------- Theme and zoom ---------- */

  // The colours of the site come in a <meta>: a strict Content Security Policy
  // forbids a <style>.
  const colors = new CSSStyleSheet();
  document.adoptedStyleSheets.push(colors);

  // The user chooses them in the menu, the browser keeps them. Django's admin
  // has the theme under the same name, so it is the same there.
  const defaults = {theme: 'auto', 'mf-zoom': '100'};
  const systemDark = matchMedia('(prefers-color-scheme: dark)');
  // The page names it in the `theme-class` block, then there is no choice
  const themeClass = root.className;

  const setting = (name) => {
    try {
      return localStorage.getItem(name) ?? defaults[name];
    } catch {
      return defaults[name];
    }
  };

  const applySettings = (body = document) => {
    colors.replaceSync(document.querySelector('meta[name=mf-colors]')?.content ?? '');
    if (themeClass) {
      body.querySelector('[data-setting="theme"]')?.remove();
    } else {
      const theme = setting('theme');
      const dark = theme === 'dark' || (theme !== 'light' && systemDark.matches);
      root.classList.toggle('dark', dark);
      root.classList.toggle('light', !dark);
    }
    const zoom = setting('mf-zoom');
    root.style.fontSize = zoom === defaults['mf-zoom'] ? '' : `${zoom}%`;
    body.querySelectorAll('[data-setting] > [value]').forEach((item) => {
      item.toggleAttribute('selected', item.getAttribute('value') === setting(item.parentElement.dataset.setting));
    });
  };
  applySettings();
  systemDark.addEventListener('change', () => applySettings());
  // Another tab has changed them, or the page before that the user goes back from
  ['storage', 'pageshow'].forEach((type) => addEventListener(type, () => applySettings()));

  // The markup means nothing without the components, the page waits until they
  // have drawn themselves.
  const show = () => delete root.dataset.loading;
  root.dataset.loading = '';
  customElements.whenDefined('material-snackbar-host').then(() => nextFrame(show));
  setTimeout(show, 3000);

  /* ---------- Helpers ---------- */

  const session = {
    get: (name) => JSON.parse(sessionStorage.getItem(`mf-${name}`)),
    set: (name, value) => sessionStorage.setItem(`mf-${name}`, JSON.stringify(value)),
  };

  /** Go to the address the way a link in this place does, `hx-boost` and all. */
  const follow = (href, from = document.body) => {
    const link = document.createElement('a');
    link.href = href;
    link.hidden = true;
    link.setAttribute('hx-boost', from.getAttribute('hx-boost')
      ?? from.closest('[hx-boost\\:inherited]')?.getAttribute('hx-boost:inherited') ?? 'false');
    document.body.append(link);
    window.htmx?.process(link);
    if (link.dataset.htmxPowered) link.click();
    else location.assign(href);
    link.remove();
  };

  const withKey = ({ctrlKey, metaKey, shiftKey, altKey}) => ctrlKey || metaKey || shiftKey || altKey;

  const notify = (message) => customElements.whenDefined('material-snackbar-host')
    .then(() => document.querySelector('material-snackbar-host')?.enqueue(message));

  /** A message that stays until the user closes it. */
  const warn = (message) => notify({assertive: true, duration: 0, closable: true, ...message});

  /* ---------- Page ---------- */

  // The server doesn't know the size of the window. On a narrow one the open
  // navigation and the open filter would cover the page.
  const prepare = (body, url = location) => {
    applySettings(body);
    prepareTimeZones(body);
    if (!wide.matches) body.querySelector('.mf-rail')?.removeAttribute('expanded');

    const filter = body.querySelector('#filter');
    if (filter) {
      const saved = session.get('filter');
      const open = wide.matches && (saved?.path === url.pathname ? saved.open : 'active' in filter.dataset);
      filter.toggleAttribute('open', open);
      toggleOf(filter, body)?.setAttribute('aria-expanded', open);
    }

    const list = pageList(body);
    if (list) prepareColumns(list, body.querySelector('#list-columns'), url.pathname);
    prepareListLinks(body, url, list);
    prepareListEdits(body);
    if (!list || session.get('selection')?.key !== listKey(list, url)) session.set('selection', null);
    if (list) restoreSelection(list, body);
    if (list?.dataset.groupBy && !body.querySelector('#list-edit [role=alert]')) restoreGroups(list, url);
  };

  const start = () => {
    document.querySelectorAll('.mf-fieldset[data-formset]').forEach(updateFormset);
    const messages = document.querySelectorAll('#messages > p');
    messages.forEach((message, index) => {
      const link = message.querySelector('a');
      link?.remove();
      const elsewhere = link && link.pathname !== location.pathname;
      (/error|warning/.test(message.dataset.level) ? warn : notify)({
        message: message.textContent.trim(),
        // An action keeps the snackbar open. Let people dismiss it or skip ahead on touch screens.
        ...((elsewhere || index + 1 < messages.length) && {closable: true}),
        ...(elsewhere && {actionLabel: link.textContent, onAction: () => follow(link.href)}),
      });
      message.remove();
    });
    nextFrame(() => {
      if (document.activeElement === document.body) focusFirst('.mf-errors, form [error], .cell-edit[aria-invalid], .mf-group:has(.mf-error) *') || focusFirst('[autofocus]');
    });
  };

  // The browser says the title of a page that it loads. htmx only changes the
  // body, so the focus goes to the heading.
  const startNext = () => {
    start();
    nextFrame(() => {
      const heading = document.querySelector('h1');
      if (!heading || document.activeElement !== document.body) return;
      heading.tabIndex = -1;
      heading.focus({preventScroll: true});
    });
  };

  document.addEventListener('readystatechange', () => {
    if (document.readyState === 'interactive') prepare(document.body);
  });
  document.addEventListener('DOMContentLoaded', start);

  addEventListener('materialRailToggle', ({detail}) => {
    if (!wide.matches) return;
    const secure = location.protocol === 'https:' ? '; secure' : '';
    document.cookie = `mf_rail=${detail.expanded ? 'expanded' : 'collapsed'}; path=/; max-age=31536000; samesite=lax${secure}`;
  });

  // On a narrow window the navigation closes when a place in it is chosen
  addEventListener('materialSelect', ({target}) => {
    if (!wide.matches) target.closest('.mf-rail')?.collapse();
  });

  addEventListener('materialMenuSelect', ({target, detail}) => {
    if (target.dataset.href) follow(target.dataset.href, target);
    if (target.dataset.submit) document.getElementById(target.dataset.submit).requestSubmit();
    if (target.dataset.submitName) {
      // Only the chosen action is a submitter. Enter keeps the default save.
      const id = target.closest('material-split-button[form]')?.getAttribute('form');
      const form = id ? document.getElementById(id) : target.closest('form');
      if (!form) return;
      const button = Object.assign(document.createElement('button'), {
        type: 'submit', hidden: true, name: target.dataset.submitName, value: detail.value,
      });
      form.append(button);
      form.requestSubmit(button);
      button.remove();
    }
    const name = target.parentElement.dataset.setting;
    if (name) {
      localStorage.setItem(name, detail.value);
      applySettings();
      dispatchEvent(new Event('resize')); // The menu stays at its button
    }
  });

  addEventListener('click', ({target, detail}) => {
    if (target.closest?.('.mf-rail-trigger')) document.querySelector('.mf-rail').expanded = true;

    const toggle = target.closest?.('[data-toggle]');
    if (toggle) {
      const sheet = document.getElementById(toggle.dataset.toggle);
      sheet.open = !sheet.open;
      // The sheet is at the end of the page, the keyboard goes there. A click with
      // the mouse has a `detail`.
      if (sheet.open && wide.matches && !detail) nextFrame(() => focusFirst(`#${sheet.id} form *`));
    }
  });

  /* ---------- htmx ---------- */

  // `hx-boost` finds the links of the template, not the ones that the components draw
  addEventListener('click', (event) => {
    const link = event.composedPath().find((node) => node.localName === 'a');
    if (!link?.href || link.dataset.htmxPowered || event.defaultPrevented || withKey(event)
      || link.target || link.download || link.getAttribute('href').startsWith('#')) return;
    event.preventDefault();
    follow(link.getAttribute('href'), document.contains(link) ? link : event.target);
  });

  // A click with a key is for the browser, such as a new tab. htmx 4.0.2 cancels it.
  addEventListener('click', (event) => {
    if (withKey(event) && event.target.closest?.('a[href]')) event.stopPropagation();
  }, true);

  /** A link, a form, back and forward. Not the `hx-get` of a template. */
  const isReturn = ({request: {headers}}) => 'HX-History-Restore-Request' in headers;
  const isPage = (ctx) => ctx.target === document.body && ('HX-Boosted' in ctx.request.headers || isReturn(ctx));

  // Every answer of the server has a new nonce, the browser wants the one of the
  // first page. Only the nonce of the policy is replaced: a script that somebody
  // has smuggled into the page has another one and stays blocked.
  const readPage = async (response) => {
    const html = await response.text();
    const [, own] = /'nonce-([^']+)/.exec([...response.headers]) ?? [];
    return own ? html.replaceAll(own, nonce) : html;
  };

  // With `'strict-dynamic'` in the policy, everything that a script adds to the page
  // may run. What the browser stops in a full load is left out here.
  const dropScripts = (page, {headers}) => {
    if (!headers.get('content-security-policy')?.includes("'strict-dynamic'")) return;
    page.querySelectorAll('script').forEach((script) => {
      if (script.nonce !== nonce && /^$|script|module|map/.test(script.type)) script.remove();
    });
  };

  const source = (node) => node.outerHTML.replace(/ nonce="[^"]*"/, '');

  /** What has to be the same to change only the body of the page. */
  const frame = ({documentElement, head, body}) => [
    documentElement.lang, documentElement === root ? themeClass : documentElement.className,
    body.getAttribute('hx-boost:inherited'), ...[...head.querySelectorAll('[data-track]')].map(source),
  ].join();

  /** The styles and the scripts that only some pages have, such as `form.media`, in their order. */
  const loadHead = async (head) => {
    for (const node of head.querySelectorAll('link[rel=stylesheet], style, script')) {
      if ([...document.head.children].some((loaded) => source(loaded) === source(node))) continue;
      const copy = document.createElement(node.localName);
      [...node.attributes].forEach(({name, value}) => copy.setAttribute(name, value));
      copy.textContent = node.textContent;
      const ready = new Promise((resolve) => { copy.onload = copy.onerror = resolve; });
      document.head.append(copy);
      if (copy.src || copy.href) await ready;
    }
  };

  const leave = (url, {anchor = ''}) => location.assign(Object.assign(new URL(url, location), {hash: anchor}));

  /** The file that a form answers with. */
  const save = async (response) => {
    const [, encoded, name] = /filename\*=utf-8''([^;]+)|filename="?([^";]+)/i
      .exec(response.headers.get('content-disposition')) ?? [];
    const link = document.createElement('a');
    link.download = encoded ? decodeURIComponent(encoded) : name ?? '';
    link.href = URL.createObjectURL(await response.blob());
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  };

  const loadPage = async (url, options, loading) => {
    const response = await fetch(url, {...options, signal: loading.signal});
    const isHtml = /html/.test(response.headers.get('content-type'));
    const html = isHtml ? await readPage(response) : '';
    const next = new DOMParser().parseFromString(html, 'text/html');
    if (frame(next) === frame(document)) {
      dropScripts(next, response);
      await loadHead(next.head);
      loading.signal.throwIfAborted();
      response.text = async () => html;
      return response;
    }

    // Not one of these pages, the browser takes over
    if (response.status !== 204) {
      if (options.method === 'GET' || response.redirected) {
        leave(response.url, options);
      } else if (isHtml) {
        document.open();
        document.write(html);
        document.close();
        window.htmx.config.history = 'reload';
        addEventListener('popstate', () => location.reload());
      } else {
        await save(response);
      }
    }
    loading.abort();
    throw loading.signal.reason;
  };

  let page;
  addEventListener('htmx:config:request', ({detail: {ctx}}) => {
    if (!isPage(ctx)) return;
    const {request} = ctx;
    // The fields of a form take the place of the query
    if (request.method === 'GET' && request.form) request.action = request.action.split('?')[0] || location.pathname;
    request.timeout = 0;
    page?.abort();
    const loading = page = new AbortController();
    ctx.fetch = (url, options) => loadPage(url, options, loading);
  });

  // Keep the live region, never insert an error page or a sign-in form into it.
  const taskUnavailable = (source) => source.replaceWith(source.dataset.unavailable);

  addEventListener('htmx:before:swap', (event) => {
    const {ctx, tasks} = event.detail;
    const source = ctx.sourceElement;
    if (!source?.matches?.('.mf-task-update')) return;
    const update = tasks[0]?.fragment;
    if (ctx.response.status === 200 && tasks.length === 1 && update?.childElementCount === 1
      && update.firstElementChild.matches('.mf-task-update')) return;
    event.preventDefault();
    taskUnavailable(source);
  });

  addEventListener('htmx:error', ({detail: {ctx}}) => {
    if (ctx?.sourceElement?.matches?.('.mf-task-update')) return taskUnavailable(ctx.sourceElement);
    if (!ctx || !isPage(ctx)) return;
    if (ctx.request.method === 'GET') leave(ctx.request.action, ctx.request);
    else warn({message: gettext('No connection to the server')});
  });

  addEventListener('htmx:before:swap', ({detail: {ctx, tasks}}) => {
    if (!isPage(ctx)) return;
    if (!isReturn(ctx)) history.replaceState({...history.state, htmx: true, top: scrollY}, '');
    const url = new URL(ctx.response.raw.url);
    // Without a redirect the page has no address of its own, it stays at the
    // one of the form. The way back leads to the form, if this is another one.
    const isAnswer = ctx.request.method !== 'GET' && !ctx.response.raw.redirected;
    const next = isAnswer ? location : url;
    if (isAnswer && url.pathname !== location.pathname) ctx.push = location.href;
    else if (next.href === location.href) ctx.push = 'false';
    dropScripts(tasks[0].fragment, ctx.response);
    prepare(tasks[0].fragment, next);
  });

  addEventListener('htmx:after:swap', ({detail: {ctx}}) => {
    if (!isPage(ctx)) return;
    // Browsers with a transition go back to the place on the page themselves
    if (isReturn(ctx) && !window.navigation?.transition) scrollTo(0, history.state.top ?? 0);
    startNext();
  });

  /* ---------- Lists ---------- */

  // Search, bulk actions and saved selection belong to the page's own list.
  const pageList = (root = document) => root.querySelector('.mf-list:not(.mf-table-slot *)');

  const tableError = (slot) => {
    const message = slot.dataset.unavailable;
    if (slot.querySelector('.mf-list')) warn({message});
    else slot.textContent = message;
  };

  addEventListener('htmx:error', ({detail: {ctx}}) => {
    if (ctx?.target?.matches?.('.mf-table-slot')) tableError(ctx.target);
  });

  addEventListener('htmx:before:swap', (event) => {
    const {ctx, tasks} = event.detail;
    const slot = ctx.target;
    if (!slot?.matches?.('.mf-table-slot')) return;
    const fragment = tasks[0]?.fragment;
    const list = fragment?.firstElementChild;
    if (ctx.response.status !== 200 || tasks.length !== 1 || fragment?.childElementCount !== 1
      || !list.matches('material-data-table.mf-list') || !list.querySelector('table')) {
      event.preventDefault();
      tableError(slot);
      return;
    }
    dropScripts(fragment, ctx.response);
    list.querySelector('table').ariaLabel = slot.parentElement.ariaLabel;
    // Resolve query-only URLs against the list that produced them, never
    // against the host page or another table on it.
    for (const link of list.querySelectorAll('thead th a[href], :scope > footer [href], :scope > footer [href-template]')) {
      const attr = link.hasAttribute('href-template') ? 'href-template' : 'href';
      link.setAttribute(attr, new URL(link.getAttribute(attr), ctx.response.raw.url).href);
    }
    prepareColumns(list);
    if (slot.contains(document.activeElement)) slot.focus({preventScroll: true});
  });

  // Only the collapse order changes. The table keeps its cells, links and inputs.
  const prepareColumns = (list, menu, path) => {
    const headers = [...list.querySelectorAll('thead th[data-column]')];
    const choices = headers.filter((th, index) => index && !th.hasAttribute('data-editable'));
    const fixed = headers.length - choices.length;
    if (headers.length < 3 || !choices.length) return;
    const key = 'mf-column:' + path;
    const ranked = [...choices].sort((a, b) => (b.dataset.priority || 0) - (a.dataset.priority || 0));
    const show = (name) => {
      const first = choices.find(th => th.dataset.column === name) ?? ranked[0];
      const order = [first, ...ranked.filter(th => th !== first)];
      order.forEach((th, index) => {
        // Two fields on a phone, a third at 30rem, a fourth at 40rem.
        // Only a full list has a desktop layout. A side sheet stays narrow.
        const position = fixed + index + 1;
        th.dataset.hideBelow = position <= 2 ? '0' : Math.min(position * 10, path ? 45 : Infinity) + 'rem';
      });
      menu?.querySelectorAll('material-menu-item').forEach(item =>
        item.toggleAttribute('selected', item.getAttribute('value') === first.dataset.column));
    };
    if (menu && choices.length > 1) {
      for (const th of choices) {
        const item = document.createElement('material-menu-item');
        item.setAttribute('value', th.dataset.column);
        item.textContent = th.textContent.trim();
        menu.append(item);
      }
      menu.addEventListener('materialMenuSelect', ({detail: {value}}) => {
        show(value);
        try {
          if (value === ranked[0].dataset.column) localStorage.removeItem(key);
          else localStorage.setItem(key, value);
        } catch { /* Storage may be disabled. */ }
      });
    }
    show(path && setting(key));
  };

  // A list and its forms share a query in this tab. Only the list URL shows it.
  const prepareListLinks = (body, url, list) => {
    if (list) {
      session.set('list', url.search ? {path: url.pathname, query: url.search.slice(1)} : null);
      return;
    }
    const saved = session.get('list');
    if (!saved) return;
    // A bookmark or an address typed in the same tab starts a new visit.
    const direct = body === document.body && !document.referrer.startsWith(location.origin + '/')
      && performance.getEntriesByType('navigation')[0]?.type === 'navigate';
    let restored = false;
    for (const link of body.querySelectorAll('[data-list-link]')) {
      const target = new URL(link.getAttribute('href'), url.href);
      if (direct || target.origin !== location.origin || target.pathname !== saved.path) continue;
      target.search = saved.query;
      link.setAttribute('href', target.href);
      restored = true;
    }
    if (!restored) {
      session.set('list', null);
      return;
    }
    // Let the server redirect straight to the right page after a save.
    body.querySelector('.mf-pane form[method=post]')?.addEventListener('formdata', ({formData}) => {
      formData.set('_list_query', saved.query);
    });
  };

  /** The same key means the same rows, on any page and in any order. */
  const listKey = (list, {href} = location) => {
    const url = new URL(href);
    url.searchParams.delete(list.dataset.page);
    url.searchParams.delete(list.dataset.order);
    url.searchParams.delete('_all');
    return url.pathname + url.search;
  };

  // Group identity survives ordering and paging. Keep choices local to this tab.
  const groupKey = (list, url) => JSON.stringify([listKey(list, url), list.dataset.groupBy]);

  const restoreGroups = (list, url) => {
    const saved = session.get('groups');
    if (saved?.key !== groupKey(list, url)) return;
    const states = new Map(saved.states);
    for (const row of list.querySelectorAll('tr.row-group[data-group]')) {
      const key = row.dataset.group;
      if (states.has(key)) row.classList.toggle('collapsed', states.get(key));
    }
  };

  addEventListener('materialGroupToggle', ({target, detail}) => {
    if (target !== pageList() || !target.dataset.groupBy) return;
    const key = groupKey(target, location);
    const saved = session.get('groups');
    const states = new Map(saved?.key === key ? saved.states : []);
    states.set(detail.group, detail.collapsed);
    session.set('groups', {key, states: [...states]});
  });

  const rowBoxes = (list) => [...list.querySelectorAll('tbody .cell-select material-checkbox')];

  const cellValue = (field) => {
    if (field.type === 'checkbox') return field.checked;
    if (field.type === 'select-multiple') return [...field.selectedOptions].map(option => option.value).sort();
    return field.value;
  };

  const prepareListEdits = (body) => {
    const form = body.querySelector('#list-edit');
    const toolbar = body.querySelector('[data-list-save]');
    if (!form || !toolbar) return;
    const refresh = () => { toolbar.hidden = !form.querySelector('.cell-edit[data-changed]'); };
    for (const field of form.querySelectorAll('.cell-edit')) {
      // On a validation error the displayed value is already an edit.
      const original = JSON.stringify(field.hasAttribute('data-original')
        ? JSON.parse(field.dataset.original) : cellValue(field));
      const changed = () => field.toggleAttribute('data-changed',
        field.validity?.badInput || JSON.stringify(cellValue(field)) !== original);
      changed();
      field.addEventListener('input', () => {
        changed();
        refresh();
      });
    }
    refresh();
  };

  const showSelection = (list, body = document) => {
    const form = body.querySelector('.mf-bulk');
    if (!form) return;
    const {all, values} = session.get('selection') ?? {values: []};
    const counter = form.querySelector('[data-count]');
    const total = list.hasAttribute('data-total') ? Number(list.dataset.total) : null;
    const count = all ? total ?? counter.dataset.all : values.length;
    form.hidden = !count || total === 0;
    counter.textContent = total === null ? count : `${count} / ${total}`;
    const announcement = total === null
      ? `${form.querySelector('material-toolbar').getAttribute('aria-label')}: ${count}`
      : gettext('%(count)s of %(total)s selected').replace('%(count)s', count).replace('%(total)s', total);
    form.previousElementSibling.textContent = form.hidden ? '' : announcement;
    form.querySelector('[data-select=all]').hidden = all || (total !== null && count >= total);
  };

  const restoreSelection = (list, body) => {
    const {all, values} = session.get('selection') ?? {values: []};
    rowBoxes(list).forEach((box) => {
      box.toggleAttribute('checked', Boolean(all) || values.includes(box.getAttribute('value')));
    });
    showSelection(list, body);
  };

  const select = (list, selection) => {
    session.set('selection', {key: listKey(list), ...selection});
    showSelection(list);
  };

  addEventListener('materialSelectionChange', ({target: list, detail}) => {
    if (!list.matches('.mf-list')) return;
    const selection = session.get('selection');
    // Restoring all rows on this page must keep the other pages selected too.
    if (selection?.all && detail.allSelected) return;
    const here = rowBoxes(list).map((box) => box.getAttribute('value'));
    const elsewhere = (selection?.values ?? []).filter((value) => !here.includes(value));
    select(list, {values: [...elsewhere, ...detail.values]});
  });

  addEventListener('click', (event) => {
    const button = event.target.closest?.('[data-select]');
    if (button) {
      const list = pageList();
      const all = button.dataset.select === 'all';
      const header = list.querySelector('[data-select-all]');
      header.checked = all;
      header.dispatchEvent(new CustomEvent('checkedChange', {bubbles: true}));
      select(list, {all, values: []});
    }
  });

  // Shift adds the column to the order, reverses it, takes it away.
  addEventListener('click', (event) => {
    const link = event.target.closest?.('.mf-list thead th a, .mf-list > footer [href]');
    if (!link || event.ctrlKey || event.metaKey || event.altKey) return;
    const slot = link.closest('.mf-table-slot');
    const multi = event.shiftKey && link.closest('th');
    if (!multi && (!slot || event.shiftKey)) return;
    const url = new URL(link.getAttribute('href'), location.href);
    if (multi) {
      const {order} = link.closest('.mf-list').dataset;
      const next = url.searchParams.get(order);
      if (!next) return;
      const name = next.replace(/^-/, '');
      const terms = [...link.closest('tr').querySelectorAll('[data-term]')]
        .sort((a, b) => a.dataset.position - b.dataset.position)
        .map((header) => header.dataset.term);
      const index = terms.findIndex((term) => term.replace(/^-/, '') === name);
      if (index < 0) terms.push(name);
      else if (next.startsWith('-')) terms[index] = next;
      else terms.splice(index, 1);
      url.searchParams.set(order, terms.join(','));
    }
    event.preventDefault();
    event.stopPropagation();
    if (slot) htmx.ajax('GET', url.href, {source: slot});
    else follow(url);
  }, true);

  addEventListener('materialSearchSubmit', ({target, detail}) => {
    if (!target.matches('.mf-toolbar')) return;
    const url = new URL(location.href);
    url.searchParams.delete(pageList()?.dataset.page ?? 'page');
    url.searchParams.delete(target.name);
    if (detail.value) url.searchParams.set(target.name, detail.value);
    follow(url);
  });

  const toggleOf = (sheet, body = document) => body.querySelector(`[data-toggle="${sheet.id}"]`);

  ['materialSheetOpen', 'materialSheetClose'].forEach((type) => addEventListener(type, ({target}) => {
    const toggle = toggleOf(target);
    toggle?.setAttribute('aria-expanded', target.open);
    // It was open from the start and doesn't know where the focus was before
    if (!target.open && target.contains(document.activeElement)) toggle?.focus();
    if (target.id === 'filter' && wide.matches) {
      session.set('filter', {path: location.pathname, open: target.open});
    }
  }));

  const lockedForms = new WeakMap();

  // Before htmx, it reads the form in the same event.
  addEventListener('submit', (event) => {
    const {target: form, submitter} = event;
    // Enter for the second time, the form is on its way already
    if (lockedForms.has(form)) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    if (!form.matches('.mf-bulk')) return;
    const {all, values} = session.get('selection');
    form.setAttribute('action', submitter.closest('[data-action]').dataset.action);
    form.querySelectorAll('[name=pk], [name=select_all]').forEach((input) => input.remove());
    (all ? [['select_all', 1]] : values.map((value) => ['pk', value])).forEach(([name, value]) => {
      form.append(Object.assign(document.createElement('input'), {type: 'hidden', name, value}));
    });
  }, true);

  addEventListener('htmx:before:request', ({detail: {ctx}}) => {
    const form = ctx.request.form;
    if (!form || ctx.sourceElement !== form) return;
    // form.elements includes external buttons such as Save beside the page title.
    const buttons = [...form.elements].filter(button =>
      button.matches('material-button, material-split-button') && !button.disabled);
    lockedForms.set(form, {ctx, buttons});
    for (const button of buttons) button.disabled = true;
  });
  addEventListener('htmx:finally:request', ({detail: {ctx}}) => {
    // After a swap htmx may point sourceElement at the new results container.
    const form = ctx.request.form;
    const lock = lockedForms.get(form);
    if (lock?.ctx !== ctx) return;
    lockedForms.delete(form);
    for (const button of lock.buttons) button.disabled = false;
  });

  /* ---------- Related objects ---------- */

  const relatedUrl = (field) => {
    const form = field.closest('form');
    const url = formUrl(form, {_related: field.getAttribute('name')});
    if (field.dataset.dependsOn) {
      url.searchParams.set('_parent', form.elements.namedItem(field.dataset.dependsOn)?.value ?? '');
    }
    return url;
  };

  const relatedValues = (field) => field.multiple ? field.values : field.value ? [field.value] : [];

  const openRelated = (origin, action) => {
    const container = origin.closest('.mf-content');
    if (!container || container.querySelector('#mf-related')) return;
    const page = document.createElement('material-side-sheet');
    page.id = 'mf-related';
    page.showClose = false;
    page.setAttribute('hx-boost:inherited', 'false');
    page.relatedOrigin = origin;
    page.previousValue = action.value;
    const previousTitle = document.title;
    page.addEventListener('materialSheetCancel', event => {
      if (page.hasAttribute('aria-busy')) event.preventDefault();
    });
    page.addEventListener('materialSheetClose', async ({target}) => {
      if (target !== page || !page.isConnected) return;
      document.title = previousTitle;
      origin.focus({preventScroll: true});
      // The native close event precedes the sheet's slide out.
      const slide = page.shadowRoot.getAnimations?.().find(animation => animation.transitionProperty === 'translate');
      await slide?.finished.catch(() => {});
      page.remove();
    });
    container.append(page);
    let url = action.url;
    if (action.action === 'lookup') {
      url = relatedUrl(origin);
      url.searchParams.set('_lookup', 'list');
    }
    htmx.ajax('GET', String(url), {source: page, target: page, select: '.mf-related-content > *', swap: 'innerHTML'});
  };

  const relatedMenu = async (button) => {
    const field = button.previousElementSibling;
    if (field.disabled || button.hasAttribute('aria-busy')) return;
    button.setAttribute('aria-busy', 'true');
    const url = relatedUrl(field);
    for (const value of relatedValues(field)) url.searchParams.append('value', value);
    const response = await fetch(url).catch(() => null);
    const data = response?.ok ? await response.json().catch(() => null) : null;
    button.removeAttribute('aria-busy');
    if (!button.isConnected) return;
    if (!data?.actions?.length) {
      warn({message: response?.ok || response?.status === 404
        ? gettext('No actions available for this selection.') : gettext('No connection to the server')});
      return;
    }
    const menu = document.createElement('material-menu');
    for (const action of data.actions) {
      const item = document.createElement('material-menu-item');
      item.textContent = action.label;
      item.leadingIcon = action.icon;
      if (action.object) item.supportingText = action.object;
      item.addEventListener('materialMenuSelect', () => openRelated(field, action));
      if (action.action === 'lookup') menu.prepend(item);
      else menu.append(item);
    }
    showMenu(button, menu);
  };

  const selectRelated = (field, values, choices, previous) => {
    const before = relatedValues(field);
    const labels = new Map(choices.map(choice => [choice.value, choice.label]));
    for (const option of field.querySelectorAll('material-option')) {
      if (option.value === previous || (field.src && labels.has(option.value))) option.remove();
      else {
        labels.delete(option.value);
        if (field.src) option.selected = false;
      }
    }
    for (const [value, label] of labels) {
      const option = document.createElement('material-option');
      option.value = value;
      option.textContent = label;
      field.append(option);
    }
    if (field.multiple) field.values = [...new Set(values)];
    else field.value = values[0] ?? '';
    // Invalidate pages fetched before the edit, including deleted options.
    if (field.src) {
      const src = field.src;
      field.src = undefined;
      field.src = src;
    }
    // A label-only change must not clear a dependent choice.
    if (before.length !== values.length || before.some((value, i) => value !== values[i])) {
      field.dispatchEvent(new Event('change', {bubbles: true}));
    }
  };

  // Only parse typed input. A key selected from the list can itself contain a comma.
  const setupLookup = (page, form) => {
    const field = page.relatedOrigin;
    const input = form.elements.namedItem('value');
    let selected = new Set(relatedValues(field));
    const sync = () => {
      for (const item of page.querySelectorAll('[data-choice]')) item.checked = selected.has(item.value);
    };
    const display = () => {
      input.value = [...selected].join(', ');
      input.error = false;
      sync();
    };
    const results = page.querySelector('#mf-lookup-results');
    prepareColumns(results.querySelector('material-data-table'));
    display();
    input.addEventListener('input', () => {
      const values = field.multiple ? input.value.split(/[,\n\t]/).map(value => value.trim()) : [input.value];
      selected = new Set(values.filter(Boolean));
      input.error = false;
      sync();
    });
    form.querySelector('[data-clear]').addEventListener('click', () => {
      selected.clear();
      display();
      input.focus();
    });
    results.addEventListener('htmx:after:swap', () => {
      const table = results.querySelector('material-data-table');
      if (table) prepareColumns(table);
      results.querySelectorAll('a[href]').forEach(link => link.target = '_blank');
      sync();
    });
    results.addEventListener('radioSelect', ({target}) => {
      if (!target.matches('[data-choice]')) return;
      selected = new Set([target.value]);
      display();
    });
    results.addEventListener('checkedChange', ({target}) => {
      if (!target.matches('[data-choice]')) return;
      if (target.checked) selected.add(target.value);
      else selected.delete(target.value);
      display();
    });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (page.hasAttribute('aria-busy')) return;
      const url = relatedUrl(field);
      url.searchParams.set('_lookup', 'resolve');
      const submitted = input.value;
      for (const value of selected) url.searchParams.append('value', value);
      page.setAttribute('aria-busy', 'true');
      const response = await fetch(url).catch(() => null);
      const data = response?.ok ? await response.json().catch(() => null) : null;
      if (!page.isConnected) return;
      page.removeAttribute('aria-busy');
      if (input.value !== submitted) return;
      if (!data?.choices) {
        input.errorText = data?.error || gettext('No connection to the server');
        input.error = true;
        input.focus();
        return;
      }
      selectRelated(field, data.choices.map(choice => choice.value), data.choices);
      page.close();
    });
  };

  const savedRelated = async (page, result) => {
    const field = page.relatedOrigin;
    if (field.hasAttribute('data-add-related')) {
      if (result.count != null) field.parentElement.setAttribute('trailing-text', result.count);
      page.close();
      notify({message: result.message});
      return;
    }
    let choice;
    if (!result.deleted) {
      // A new record may not belong to the field's queryset. Only the
      // originating form can tell us the actual value and display label.
      const url = relatedUrl(field);
      url.searchParams.set('pk', result.pk);
      const response = await fetch(url).catch(() => null);
      if (!page.isConnected) return;
      if (response?.ok) choice = await response.json().catch(() => null);
      if (!choice && response?.status !== 404) {
        page.close();
        warn({message: gettext('No connection to the server')});
        return;
      }
    }
    if (choice || page.previousValue !== undefined) {
      const values = field.multiple ? [...relatedValues(field)] : [];
      const index = values.indexOf(page.previousValue);
      if (index !== -1) values.splice(index, 1);
      if (choice) values.splice(index === -1 ? values.length : index, 0, choice.value);
      selectRelated(field, values, choice ? [choice] : [], page.previousValue);
    }
    page.close();
    if (choice || result.deleted) notify({message: result.message});
    else warn({message: gettext('The saved record is not available for this field.')});
  };

  addEventListener('click', ({target}) => {
    const add = target.closest?.('[data-add-related]');
    if (add) openRelated(add, {url: add.dataset.addRelated});
    const button = target.closest?.('.mf-relation > material-icon-button');
    if (button) relatedMenu(button);
    const page = target.closest?.('#mf-related');
    if (page && target.closest('[data-return]') && !page.matches('[aria-busy]')) page.close();
  });

  addEventListener('htmx:config:request', ({detail: {ctx}}) => {
    if (!ctx.target?.relatedOrigin) return;
    const page = ctx.target;
    page.setAttribute('aria-busy', 'true');
    ctx.fetch = async (url, options) => {
      const response = await fetch(url, {...options, redirect: 'error'});
      if (!response.ok) throw new Error(response.statusText);
      if (response.headers.get('content-type')?.includes('text/html')) {
        const html = await readPage(response);
        const next = new DOMParser().parseFromString(html, 'text/html');
        if (!next.querySelector('.mf-related-content')) throw new Error('Missing related page');
        dropScripts(next, response);
        await loadHead(next.head);
        response.text = async () => html;
      }
      return response;
    };
  });

  addEventListener('htmx:after:request', (event) => {
    const {ctx} = event.detail;
    if (!ctx.target?.relatedOrigin || !ctx.response.headers.get('content-type')?.includes('application/json')) return;
    event.preventDefault();
    ctx.target.inert = true;
    savedRelated(ctx.target, JSON.parse(ctx.text));
  });

  addEventListener('htmx:before:swap', ({detail: {ctx, tasks}}) => {
    if (!ctx.target?.relatedOrigin) return;
    const fragment = tasks[0].fragment;
    dropScripts(fragment, ctx.response);
    prepareTimeZones(fragment);
    fragment.querySelectorAll('material-autocomplete[src]').forEach(field => {
      field.setAttribute('src', new URL(field.getAttribute('src'), ctx.response.raw.url).href);
    });
    fragment.querySelectorAll('a[href]').forEach(link => link.target = '_blank');
  });

  addEventListener('htmx:after:swap', ({detail: {ctx}}) => {
    const page = ctx.target;
    if (!page?.relatedOrigin || !page.isConnected) return;
    page.removeAttribute('aria-busy');
    page.querySelectorAll('.mf-fieldset[data-formset]').forEach(updateFormset);
    const lookup = page.querySelector('#mf-lookup');
    if (lookup) setupLookup(page, lookup);
    if (!page.open) page.show();
    else nextFrame(() => focusFirst('.mf-errors, form [error], .mf-group:has(.mf-error) *', page));
  });

  addEventListener('htmx:error', ({detail: {ctx}}) => {
    if (!ctx?.target?.relatedOrigin) return;
    ctx.target.removeAttribute('aria-busy');
    if (!ctx.target.childElementCount) ctx.target.remove();
    warn({message: gettext('No connection to the server')});
  });

  addEventListener('change', ({target}) => {
    if (target.matches('.mf-avatar-upload input')) uploadAvatar(target);
  });

  /** The middle of the picture, 256 by 256. */
  const uploadAvatar = async (input) => {
    try {
      const image = await createImageBitmap(input.files[0]);
      const side = Math.min(image.width, image.height);
      const canvas = Object.assign(document.createElement('canvas'), {width: 256, height: 256});
      canvas.getContext('2d').drawImage(
        image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, 256, 256);
      const blob = await new Promise((resolve) => { canvas.toBlob(resolve); });
      const files = new DataTransfer();
      files.items.add(new File([blob], 'avatar.png', {type: 'image/png'}));
      input.files = files.files;
      input.form.requestSubmit();
    } catch {
      warn({message: gettext('The file is not an image')});
    }
  };
})();
