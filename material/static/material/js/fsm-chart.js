// django-fsm supplies the graph. Dagre only lays out the labels, boxes and routes.
(() => {
  const layout = (host, ctx) => {
    const graph = new dagre.graphlib.Graph({multigraph: true});
    graph.setGraph({marginx: 32, marginy: 27, nodesep: 48, ranksep: 72, edgesep: 36});
    const label = (text, node) => {
      const font = (node ? '500 16px ' : '400 14px ') + getComputedStyle(host).fontFamily;
      ctx.font = font;
      const lines = [''];
      for (const word of text.split(/\s+/)) {
        const last = lines.length - 1;
        const next = lines[last] ? lines[last] + ' ' + word : word;
        if (lines[last] && ctx.measureText(next).width > 210) lines.push(word);
        else lines[last] = next;
      }
      const width = Math.max(...lines.map(line => ctx.measureText(line).width));
      return {font, lines, width: Math.max(node ? 128 : 0, width + (node ? 52 : 24)),
        height: 20 * lines.length + (node ? 32 : 10)};
    };

    host.querySelectorAll('[data-state]').forEach((row) => {
      const id = row.dataset.state;
      graph.setNode(id, {...label(row.querySelector('strong').textContent, true),
        current: row.hasAttribute('aria-current')});
      row.querySelectorAll('[data-target]').forEach((edge, i) => {
        graph.setEdge(id, edge.dataset.target, {
          ...label(edge.querySelector('span').textContent, false), labelpos: 'c',
        }, String(i));
      });
    });
    dagre.layout(graph);
    return graph;
  };

  const draw = (host, canvas) => {
    const ctx = canvas.getContext('2d');
    const graph = layout(host, ctx);
    const {width, height} = graph.graph();
    // Keep the complete image for export. Only the viewer changes the zoom.
    const scale = Math.min(4, 8192 / Math.max(width, height), Math.sqrt(16000000 / (width * height)));
    canvas.width = Math.ceil(width * scale);
    canvas.height = Math.ceil(height * scale);
    ctx.scale(scale, scale);
    const style = getComputedStyle(host);
    const color = (name) => style.getPropertyValue('--md-sys-color-' + name).trim();
    const sheet = style.getPropertyValue('--mf-sheet').trim();
    ctx.fillStyle = sheet;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineWidth = 1.7;
    ctx.lineJoin = 'round';

    const box = ({x, y, width, height, font, lines}, fill, ink, radius) => {
      ctx.fillStyle = fill;
      ctx.beginPath();
      ctx.roundRect(x - width / 2, y - height / 2, width, height, radius);
      ctx.fill();
      ctx.fillStyle = ink;
      ctx.font = font;
      lines.forEach((line, i) => ctx.fillText(line, x, y + 10 * (2 * i + 1 - lines.length)));
    };

    const edges = graph.edges().map(edge => graph.edge(edge));
    for (const {points} of edges) {
      ctx.strokeStyle = ctx.fillStyle = color('outline');
      ctx.beginPath();
      for (const point of points) ctx.lineTo(point.x, point.y);
      ctx.stroke();
      const end = points.at(-1);
      const prev = points.at(-2);
      ctx.save();
      ctx.translate(end.x, end.y);
      ctx.rotate(Math.atan2(end.y - prev.y, end.x - prev.x));
      ctx.beginPath();
      ctx.moveTo(1, 0);
      ctx.lineTo(-10, -5);
      ctx.lineTo(-10, 5);
      ctx.fill();
      ctx.restore();
    }
    for (const edge of edges) box(edge, sheet, color('on-surface-variant'), 8);
    for (const id of graph.nodes()) {
      const node = graph.node(id);
      const tone = node.current ? 'primary' : 'secondary-container';
      box(node, color(tone), color('on-' + tone), 14);
      if (node.current) {
        ctx.strokeStyle = sheet;
        ctx.beginPath();
        ctx.roundRect(node.x - node.width / 2 + 4, node.y - node.height / 2 + 4,
          node.width - 8, node.height - 8, 10);
        ctx.stroke();
      }
    }
  };

  class StateChart extends HTMLElement {
    async connectedCallback() {
      const canvas = this.querySelector('canvas');
      if (!canvas || !window.dagre) return;
      await document.fonts.ready;
      if (!this.isConnected || this.observer) return;
      draw(this, canvas);
      this.querySelector('material-diagram').hidden = false;
      this.querySelector('details').open = false;
      this.querySelectorAll('[data-export]').forEach(button => button.hidden = false);
      this.addEventListener('click', this.download);
      this.observer = new MutationObserver(() => draw(this, canvas));
      this.observer.observe(document.documentElement, {attributeFilter: ['class']});
    }

    disconnectedCallback() {
      this.removeEventListener('click', this.download);
      this.observer?.disconnect();
      this.observer = null;
    }

    download(event) {
      if (!event.target.closest('[data-export]')) return;
      this.querySelector('canvas').toBlob((blob) => {
        if (!blob) return;
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = this.dataset.filename;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      });
    }
  }

  customElements.define('mf-state-chart', StateChart);
})();
