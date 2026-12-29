// Natural Earth, public domain. A regional extract of the 1:50m lakes,
// boundaries and populated places, with 1:10m river lines. No tile service.
(() => {
  const source = new ol.source.Vector({
    url: document.currentScript.dataset.source,
    format: new ol.format.GeoJSON(),
    attributions: '<a href="https://www.naturalearthdata.com/">Natural Earth</a>',
  });
  const stroke = (color, width, lineDash) => new ol.style.Stroke({color, width, lineDash});
  const fill = color => new ol.style.Fill({color});
  const layers = {
    province: new ol.style.Style({stroke: stroke('#d1cfc4', 1)}),
    border: new ol.style.Style({stroke: stroke('#9e95a0', 1.5, [6, 4]), zIndex: 2}),
    river: new ol.style.Style({stroke: stroke('#9dcbdc', 1)}),
    lake: new ol.style.Style({fill: fill('#b6ddeb'), stroke: stroke('#93c1d7', 1), zIndex: 1}),
  };
  const city = feature => new ol.style.Style({
    image: new ol.style.Circle({radius: 3, fill: fill('#455a64'), stroke: stroke('white', 1.5)}),
    text: new ol.style.Text({
      text: feature.get('name'), offsetY: -12, font: '500 12px Roboto, sans-serif',
      fill: fill('#37474f'), stroke: stroke('#fff', 3),
    }),
    zIndex: 3,
  });
  MapWidget.layerBuilder.greatLakes = () => new ol.layer.Vector({
    source, declutter: true, background: '#f3f2e9',
    style: feature => layers[feature.get('layer')] ?? city(feature),
  });
})();
