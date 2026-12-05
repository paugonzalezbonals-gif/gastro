let state = { establishments: [], products: [], stats: null, sample: false };
let view = 'overview';
let marketLimit = 60;
const app = document.querySelector('#app');
const modal = document.querySelector('#modal');
const STATIC_PAGES = location.hostname.endsWith('github.io');

const VENUE_LABELS = {
  restaurant: 'Restaurante',
  bar_cafe: 'Bar / Cafetería',
  takeaway: 'Take away / Rápida',
  nightlife_bar: 'Bar musical / Pub',
  cocktail_bar: 'Coctelería / Xampanyeria',
  bakery_gelateria: 'Panadería / Pastelería',
  food_tasting: 'Alimentación degustación',
  hotel: 'Alojamiento',
};

const NEIGHBORHOODS = ['Sarrià', 'Sant Gervasi', 'Santaló', 'Galvany'];

const esc = s =>
  String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[c]));

const money = n =>
  new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR' }).format(n || 0);

const api = async (path, method = 'GET', body) => {
  if (STATIC_PAGES) {
    if (path === '/data' && method === 'GET') {
      const response = await fetch(new URL('data.json', document.baseURI));
      if (!response.ok) throw Error('No se pudo cargar el catálogo publicado.');
      return response.json();
    }
    throw Error('La versión de GitHub Pages es de consulta. Para editar o sincronizar cartas, usa el servidor Gastro Intelligence.');
  }
  const r = await fetch('/api' + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json();
  if (!r.ok) throw Error(d.error || 'No se pudo completar la operación');
  return d;
};

const reload = async () => {
  state = await api('/data');
  if (STATIC_PAGES && !document.querySelector('#pages-notice')) {
    document.querySelector('main').insertAdjacentHTML('afterbegin', '<div id="pages-notice" class="pages-notice">Versión pública de consulta · Datos de la última exportación</div>');
  }
};

function toast(s) {
  const x = document.querySelector('#toast');
  x.textContent = s;
  x.classList.add('show');
  setTimeout(() => x.classList.remove('show'), 3200);
}

function head(t, p, c = '') {
  return `<div class="head"><div><h2>${t}</h2><p>${p}</p></div><div class="head-actions">${c}</div></div>`;
}

function closeModal() {
  modal.hidden = true;
  modal.innerHTML = '';
}

modal.addEventListener('click', e => {
  if (e.target === modal) closeModal();
});

function go() {
  document
    .querySelectorAll('#nav button[data-view]')
    .forEach(x => x.classList.toggle('active', x.dataset.view === view));
  const titles = {
    overview: 'Resumen',
    market: 'Mercado local',
    prices: 'Precios comparables',
    opportunities: 'Oportunidades',
    advisor: 'Asesor de mercado',
    admin: 'Datos y API',
  };
  const n = titles[view];
  document.querySelector('#crumb').textContent = n;
  document.querySelector('#title').textContent =
    view === 'overview' ? 'Inteligencia local para tu restaurante' : n;
  ({ overview, market, prices, opportunities, advisor, admin }[view])();
}

async function syncBarcelonaOpenData(btn, opts = {}) {
  const prev = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Obteniendo datos…';
  }
  try {
    const res = await api('/locals/fetch', 'POST', {
      provider: opts.provider || 'bcn_all',
      district: opts.district || 'Sarrià-Sant Gervasi',
      include_bakeries: opts.include_bakeries ?? true,
    });
    await reload();
    toast(
      `Datos actualizados: ${res.fetched} obtenidos (${res.inserted} nuevos, ${res.updated} enriquecidos)`
    );
    go();
  } catch (err) {
    toast(err.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = prev;
    }
  }
}

function overview() {
  const totalLocals = state.establishments.length;
  const totalRestaurants = state.establishments.filter(x => x.venue_type === 'restaurant').length;
  const avg = state.products.length
    ? state.products.reduce((a, x) => a + x.price, 0) / state.products.length
    : 0;
  const lastSync = state.stats?.sync_runs?.[0];
  const zoneCounts = NEIGHBORHOODS.map(n => ({
    name: n,
    count: state.establishments.filter(x => x.neighborhood === n).length,
  }));
  const maxZone = Math.max(1, ...zoneCounts.map(z => z.count));

  const typeCounts = Object.entries(
    state.establishments.reduce((acc, x) => {
      const k = x.venue_type || 'restaurant';
      acc[k] = (acc[k] || 0) + 1;
      return acc;
    }, {})
  ).sort((a, b) => b[1] - a[1]);

  app.innerHTML =
    head(
      'Una visión clara de tu mercado',
      'Sarrià · Sant Gervasi · Santaló · Galvany · Datos oficiales de locales y restaurantes',
      `<button class="btn alt" id="ov-sync">Obtener locales Barcelona</button>`
    ) +
    `<div class="grid metrics">
      <div class="card">
        <span class="label">Locales registrados</span>
        <div class="value">${totalLocals}</div>
        <span class="foot">${totalRestaurants} restaurantes · ${totalLocals - totalRestaurants} otros locales</span>
      </div>
      <div class="card">
        <span class="label">Precio medio observado</span>
        <div class="value">${state.products.length ? money(avg) : '—'}</div>
        <span class="foot">${state.products.length} observaciones de carta</span>
      </div>
      <div class="card">
        <span class="label">Categorías culinarias</span>
        <div class="value">${new Set(state.establishments.map(x => x.category)).size}</div>
        <span class="foot">En el área analizada</span>
      </div>
      <div class="card">
        <span class="label">Última sincronización</span>
        <div class="value" style="font-size:19px">${esc(lastSync ? lastSync.created_at.slice(0, 10) : state.products[0]?.date || 'Manual')}</div>
        <span class="foot">${lastSync ? `${lastSync.fetched} registros vía ${esc(lastSync.provider)}` : 'Sin sync automático aún'}</span>
      </div>
    </div>
    <div class="grid dash">
      <div class="card">
        <div class="card-head">
          <h3 class="section-title">Locales y restaurantes por barrio</h3>
          <a data-view="market">Explorar mapa →</a>
        </div>
        ${zoneCounts
          .map(
            z => `<div class="bar">
              <label>${esc(z.name)}</label>
              <div class="track"><div class="fill" style="width:${Math.max(4, Math.round((z.count / maxZone) * 100))}%"></div></div>
              <b>${z.count}</b>
            </div>`
          )
          .join('')}
      </div>
      <div class="card">
        <div class="card-head">
          <h3 class="section-title">Tipología de locales</h3>
          <a data-view="admin">Ver API →</a>
        </div>
        ${
          typeCounts.length
            ? typeCounts
                .slice(0, 5)
                .map(
                  ([k, count]) => `<div class="bar">
                    <label>${esc(VENUE_LABELS[k] || k)}</label>
                    <div class="track"><div class="fill" style="background:#bd7354;width:${Math.max(4, Math.round((count / Math.max(1, totalLocals)) * 100))}%"></div></div>
                    <b>${count}</b>
                  </div>`
                )
                .join('')
            : '<div class="empty">Sin locales cargados.</div>'
        }
        <div class="insight">
          <div class="ico">€</div>
          <div>
            <strong>Observaciones de precios</strong>
            <p>${range('Menús')} · ${range('Desayunos')}</p>
          </div>
        </div>
      </div>
    </div>`;
  document.querySelector('#ov-sync').onclick = e => syncBarcelonaOpenData(e.currentTarget);
  links();
}

function range(cat) {
  const a = state.products.filter(x => x.category === cat);
  return a.length
    ? `${cat}: ${money(Math.min(...a.map(x => x.price)))}–${money(Math.max(...a.map(x => x.price)))} (n=${a.length})`
    : `${cat}: sin observaciones`;
}

function projectCoord(lat, lon) {
  const minLat = 41.388;
  const maxLat = 41.414;
  const minLon = 2.11;
  const maxLon = 2.156;
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const x = clamp(((lon - minLon) / (maxLon - minLon)) * 88 + 6, 4, 96);
  const y = clamp((1 - (lat - minLat) / (maxLat - minLat)) * 78 + 10, 8, 86);
  return { x: x.toFixed(2), y: y.toFixed(2) };
}

async function openVenueModal(id) {
  try {
    const item = await api('/locals/' + id);
    const obs = item.observations || [];
    modal.hidden = false;
    modal.innerHTML = `<div class="modal-card">
      <div class="card-head">
        <div>
          <span class="tag">${esc(VENUE_LABELS[item.venue_type] || item.venue_type)}</span>
          <h2 style="margin:8px 0 4px;font-family:'Space Grotesk'">${esc(item.name)}</h2>
          <p style="margin:0;color:var(--muted);font-size:12px">${esc(item.neighborhood)}${item.official_neighborhood ? ` (${esc(item.official_neighborhood)})` : ''} · ${esc(item.category)} · ${esc(item.price)}</p>
        </div>
        <button class="btn alt sm" id="m-close">Cerrar</button>
      </div>
      <div class="detail-grid">
        <div class="detail-item"><small>Dirección</small>${esc(item.address || 'No disponible')}${item.postal_code ? ` · ${esc(item.postal_code)}` : ''}</div>
        <div class="detail-item"><small>Teléfono</small>${esc(item.phone || 'No disponible')}</div>
        <div class="detail-item"><small>Horario</small>${esc(item.opening_hours || 'No registrado')}</div>
        <div class="detail-item"><small>Eje comercial / Fuente</small>${esc(item.commercial_axis || item.source || '—')}</div>
      </div>
      ${
        item.website || item.source_url
          ? `<p style="font-size:12px;margin:8px 0"><a href="${esc(item.website || item.source_url)}" target="_blank" rel="noopener">Abrir web / fuente original ↗</a></p>`
          : ''
      }
      <div style="margin-top:16px">
        <div class="card-head">
          <h3 class="section-title" style="margin:0">Observaciones de precio (${obs.length})</h3>
          <div class="head-actions">
            ${
              item.website || (item.source_url && !item.source_url.includes('opendata-ajuntament.barcelona.cat'))
                ? `<button class="btn sm" id="m-sync">Extraer precios de carta</button>`
                : ''
            }
            <button class="btn alt sm" id="m-edit">Editar ficha</button>
          </div>
        </div>
        ${
          obs.length
            ? `<div style="margin-top:10px">${obs
                .map(
                  o => `<div class="row" style="padding:10px 0">
                    <div><strong>${esc(o.product)}</strong><small>${esc(o.category)} · ${esc(o.source)} · ${esc(o.date)}</small></div>
                    <strong class="right">${money(o.price)}</strong>
                  </div>`
                )
                .join('')}</div>`
            : '<div class="empty" style="padding:16px">Aún no hay precios registrados para este local.</div>'
        }
      </div>
    </div>`;
    document.querySelector('#m-close').onclick = closeModal;
    document.querySelector('#m-edit').onclick = () => openEditModal(item);
    const msync = document.querySelector('#m-sync');
    if (msync) {
      msync.onclick = async () => {
        msync.disabled = true;
        msync.textContent = 'Extrayendo…';
        try {
          const r = await api('/sync', 'POST', { establishment_id: item.id, only_missing: false });
          await reload();
          toast(`Extraídos ${r.saved} precios nuevos (${r.updated} actualizados)`);
          openVenueModal(item.id);
        } catch (err) {
          toast(err.message);
          msync.disabled = false;
          msync.textContent = 'Extraer precios de carta';
        }
      };
    }
  } catch (err) {
    toast(err.message);
  }
}

function openEditModal(item) {
  modal.hidden = false;
  modal.innerHTML = `<div class="modal-card">
    <div class="card-head">
      <h3 class="section-title" style="margin:0">Editar: ${esc(item.name)}</h3>
      <button class="btn alt sm" id="e-close">Cancelar</button>
    </div>
    <form id="edit-form" class="form" style="margin-top:14px">
      <label>Nombre<input name="name" value="${esc(item.name)}" required></label>
      <div class="formrow">
        <label>Barrio<select name="neighborhood">${NEIGHBORHOODS.map(
          n => `<option ${item.neighborhood === n ? 'selected' : ''}>${n}</option>`
        ).join('')}</select></label>
        <label>Tipo de local<select name="venue_type">${Object.entries(VENUE_LABELS)
          .map(
            ([k, v]) =>
              `<option value="${k}" ${item.venue_type === k ? 'selected' : ''}>${esc(v)}</option>`
          )
          .join('')}</select></label>
      </div>
      <div class="formrow">
        <label>Categoría<input name="category" value="${esc(item.category)}" required></label>
        <label>Rango de precio<select name="price">${['€', '€€', '€€€', '€€€€']
          .map(p => `<option ${item.price === p ? 'selected' : ''}>${p}</option>`)
          .join('')}</select></label>
      </div>
      <div class="formrow">
        <label>Dirección<input name="address" value="${esc(item.address || '')}"></label>
        <label>Teléfono<input name="phone" value="${esc(item.phone || '')}"></label>
      </div>
      <label>Web / URL carta<input name="website" value="${esc(item.website || item.source_url || '')}" placeholder="https://..."></label>
      <label>Horario<input name="opening_hours" value="${esc(item.opening_hours || '')}"></label>
      <div class="head-actions" style="justify-content:flex-end;margin-top:6px">
        <button type="submit" class="btn">Guardar cambios</button>
      </div>
    </form>
  </div>`;
  document.querySelector('#e-close').onclick = closeModal;
  document.querySelector('#edit-form').onsubmit = async e => {
    e.preventDefault();
    const payload = Object.fromEntries(new FormData(e.currentTarget));
    try {
      await api('/establishments/' + item.id, 'PUT', payload);
      await reload();
      closeModal();
      toast('Establecimiento actualizado');
      go();
    } catch (err) {
      toast(err.message);
    }
  };
}

function market() {
  const categories = [...new Set(state.establishments.map(x => x.category))].sort();
  const types = [...new Set(state.establishments.map(x => x.venue_type || 'restaurant'))];

  app.innerHTML =
    head(
      'Directorio y mapa de locales',
      'Restaurantes, bares, cafeterías y locales de alimentación en Sarrià–Sant Gervasi',
      `<a class="btn alt" id="csv-btn" href="/api/locals?format=csv" target="_blank">Exportar CSV</a>
       <button class="btn" id="mk-sync">Actualizar Open Data</button>`
    ) +
    `<div class="filters">
      <select class="select" id="zone">
        <option value="">Todos los barrios</option>
        ${NEIGHBORHOODS.map(x => `<option value="${x}">${x}</option>`).join('')}
      </select>
      <select class="select" id="vtype">
        <option value="">Todos los locales</option>
        ${types.map(t => `<option value="${esc(t)}">${esc(VENUE_LABELS[t] || t)}</option>`).join('')}
      </select>
      <select class="select" id="cat">
        <option value="">Todas las categorías</option>
        ${categories.map(x => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}
      </select>
      <input class="input" id="search" placeholder="Buscar por nombre, calle o eje comercial…">
    </div>
    <div class="mapgrid">
      <div class="map" id="map-box">
        <span class="map-caption">SARRIÀ · SANT GERVASI · GALVANY</span>
        <div id="pins"></div>
        <div class="map-legend">
          <span><i style="background:#744d38"></i>Restaurante</span>
          <span><i style="background:#bd7354"></i>Bar / Café</span>
          <span><i style="background:#4e7a96"></i>Take away</span>
          <span><i style="background:#5c8a58"></i>Panadería / Degustación</span>
          <span><i style="background:#8a567d"></i>Copas / Coctelería</span>
        </div>
      </div>
      <div class="card list" id="places"></div>
    </div>`;

  const zone = document.querySelector('#zone');
  const vtype = document.querySelector('#vtype');
  const cat = document.querySelector('#cat');
  const search = document.querySelector('#search');
  const places = document.querySelector('#places');
  const pins = document.querySelector('#pins');
  const csvBtn = document.querySelector('#csv-btn');

  const fill = () => {
    const z = zone.value;
    const t = vtype.value;
    const c = cat.value;
    const q = search.value.trim().toLowerCase();

    const csvParams = new URLSearchParams({ format: 'csv' });
    if (z) csvParams.set('neighborhood', z);
    if (t) csvParams.set('type', t);
    if (c) csvParams.set('category', c);
    if (q) csvParams.set('q', q);
    csvBtn.href = '/api/locals?' + csvParams.toString();

    const rows = state.establishments.filter(
      x =>
        (!z || x.neighborhood === z) &&
        (!t || (x.venue_type || 'restaurant') === t) &&
        (!c || x.category === c) &&
        (!q ||
          x.name.toLowerCase().includes(q) ||
          (x.address || '').toLowerCase().includes(q) ||
          (x.official_neighborhood || '').toLowerCase().includes(q) ||
          (x.commercial_axis || '').toLowerCase().includes(q))
    );

    const geocoded = rows.filter(x => x.lat != null && x.lon != null).slice(0, 260);
    pins.innerHTML = geocoded
      .map(x => {
        const { x: px, y: py } = projectCoord(x.lat, x.lon);
        return `<span class="pin type-${esc(x.venue_type || 'restaurant')}" style="left:${px}%;top:${py}%" title="${esc(x.name)} · ${esc(x.address || x.neighborhood)}" data-id="${x.id}"></span>`;
      })
      .join('');
    pins.querySelectorAll('.pin').forEach(p => {
      p.onclick = () => openVenueModal(p.dataset.id);
    });

    const visible = rows.slice(0, marketLimit);
    places.innerHTML = rows.length
      ? `<div class="row" style="background:#faf8f5;font-size:11px;color:var(--muted)">
          <span>Mostrando <b>${visible.length}</b> de <b>${rows.length}</b> locales (${geocoded.length} geolocalizados en mapa)</span>
        </div>` +
        visible
          .map(
            x => `<div class="row clickable" data-id="${x.id}">
              <div class="dot">${esc(x.name.slice(0, 2).toUpperCase())}</div>
              <div>
                <strong>${esc(x.name)}</strong>
                <small>${esc(x.neighborhood)} · ${esc(x.category)} · ${esc(x.price)}${x.address ? ` · ${esc(x.address)}` : ''}</small>
              </div>
              <div class="right">
                <span class="tag ${x.venue_type === 'restaurant' ? '' : x.venue_type === 'bar_cafe' ? 'orange' : 'blue'}">${esc(VENUE_LABELS[x.venue_type] || x.venue_type || 'Local')}</span>
              </div>
            </div>`
          )
          .join('') +
        (rows.length > marketLimit
          ? `<div class="empty" style="padding:14px"><button class="btn alt sm" id="more-btn">Cargar más (${rows.length - marketLimit} restantes)</button></div>`
          : '')
      : '<div class="empty">No hay resultados con estos filtros.</div>';

    places.querySelectorAll('.row.clickable').forEach(r => {
      r.onclick = () => openVenueModal(r.dataset.id);
    });
    const more = document.querySelector('#more-btn');
    if (more) {
      more.onclick = () => {
        marketLimit += 80;
        fill();
      };
    }
  };

  [zone, vtype, cat, search].forEach(el =>
    el.addEventListener('input', () => {
      marketLimit = 60;
      fill();
    })
  );
  document.querySelector('#mk-sync').onclick = e => syncBarcelonaOpenData(e.currentTarget);
  fill();
}

function prices() {
  app.innerHTML =
    head(
      'Precios comparables',
      'Precios publicados por restaurantes y capturados con fuente directa',
      `<a class="btn alt" href="/api/observations?format=csv" target="_blank">Exportar CSV</a>
       <button class="btn" data-view="admin">Añadir observación</button>`
    ) +
    `<div class="filters">
      <select class="select" id="pf">
        <option>Todos los productos</option>
        ${[...new Set(state.products.map(x => x.product))].map(x => `<option>${esc(x)}</option>`).join('')}
      </select>
      <span class="tag">Fuente enlazada = publicada online</span>
    </div>
    <div class="card table">
      <div class="card-head">
        <h3 class="section-title">Observaciones con trazabilidad</h3>
        <span class="tag orange">${state.products.length} registros</span>
      </div>
      <div class="wrap">
        <table>
          <thead><tr><th>Producto</th><th>Establecimiento</th><th>Precio</th><th>Fuente original</th><th>Consultado</th><th></th></tr></thead>
          <tbody id="pb"></tbody>
        </table>
      </div>
    </div>`;

  const pf = document.querySelector('#pf');
  const pb = document.querySelector('#pb');
  const fill = () => {
    pb.innerHTML =
      state.products
        .filter(x => pf.value === 'Todos los productos' || x.product === pf.value)
        .map(
          x => `<tr>
            <td><strong>${esc(x.product)}</strong><br><span class="foot">${esc(x.category)}</span></td>
            <td>${esc(x.establishment)} · ${esc(x.neighborhood)}</td>
            <td><strong>${money(x.price)}</strong></td>
            <td>${x.source_url ? `<a href="${esc(x.source_url)}" target="_blank" rel="noopener">${esc(x.source)} ↗</a>` : esc(x.source)}${x.verified ? '<br><span class="tag">Fuente oficial</span>' : '<br><span class="tag orange">Por verificar</span>'}</td>
            <td>${esc(x.date)}</td>
            <td><button class="btn danger sm del-obs" data-id="${x.id}">Eliminar</button></td>
          </tr>`
        )
        .join('') || '<tr><td colspan="6" class="empty">No hay observaciones de precios todavía. Añádelas en Datos y API o sincroniza cartas con JSON-LD.</td></tr>';
    pb.querySelectorAll('.del-obs').forEach(b => {
      b.onclick = async () => {
        try {
          await api('/observations/' + b.dataset.id, 'DELETE');
          await reload();
          toast('Observación eliminada');
          prices();
        } catch (err) {
          toast(err.message);
        }
      };
    });
  };
  pf.oninput = fill;
  fill();
  links();
}

function opportunities() {
  const cats = [...new Set(state.products.map(x => x.category))];
  const zoneStats = NEIGHBORHOODS.map(z => {
    const all = state.establishments.filter(x => x.neighborhood === z);
    const rest = all.filter(x => x.venue_type === 'restaurant').length;
    const bars = all.filter(x => x.venue_type === 'bar_cafe').length;
    const take = all.filter(x => x.venue_type === 'takeaway').length;
    return { z, total: all.length, rest, bars, take };
  });

  app.innerHTML =
    head(
      'Oportunidades y densidad',
      'Señales descriptivas de competencia por zona y rangos de precios observados'
    ) +
    `<div class="grid" style="grid-template-columns:repeat(2,1fr);margin-bottom:16px">
      ${zoneStats
        .map(
          s => `<div class="card op">
            <div class="score">${s.total}</div>
            <div>
              <h3>${esc(s.z)}</h3>
              <p>${s.rest} restaurantes · ${s.bars} bares/cafeterías · ${s.take} take away. Ratio restaurantes sobre total de locales: ${s.total ? Math.round((s.rest / s.total) * 100) : 0}%.</p>
            </div>
          </div>`
        )
        .join('')}
    </div>` +
    (cats.length
      ? `<div class="grid" style="grid-template-columns:repeat(2,1fr)">${cats
          .map(c => {
            const a = state.products.filter(x => x.category === c);
            const avg = a.reduce((s, x) => s + x.price, 0) / a.length;
            return `<div class="card op">
              <div class="score">${a.length}</div>
              <div>
                <h3>${esc(c)}</h3>
                <p>Precio medio ${money(avg)}, rango ${money(Math.min(...a.map(x => x.price)))}–${money(Math.max(...a.map(x => x.price)))}. Basado en ${a.length} observaciones almacenadas.</p>
              </div>
            </div>`;
          })
          .join('')}</div>`
      : '<div class="card empty">Añade observaciones de precio para cruzar densidad de competencia con precios de carta.</div>');
}

function advisor() {
  app.innerHTML =
    head(
      'Asesor de mercado',
      'Respuestas calculadas exclusivamente con los registros de la base SQLite'
    ) +
    `<div class="card chat">
      <div class="chatwin" id="cw">
        <div class="msg ai"><div class="ai">GI</div><p>Puedo resumir el censo de locales, restaurantes por barrio, tipologías, ejes comerciales y precios guardados en tu base de datos.</p></div>
        <div class="suggestions">
          <button class="tag" data-q="Cuántos locales y restaurantes hay por barrio">Locales por barrio</button>
          <button class="tag" data-q="Qué tipos de locales hay">Tipos de locales</button>
          <button class="tag" data-q="Resume los precios observados">Precios observados</button>
          <button class="tag" data-q="Principales categorías culinarias">Categorías</button>
        </div>
      </div>
      <form class="chatform" id="cf">
        <input id="cq" placeholder="Pregunta sobre locales, restaurantes, barrios o precios…" required>
        <button class="btn">Consultar</button>
      </form>
    </div>`;
  document.querySelectorAll('[data-q]').forEach(b => (b.onclick = () => answer(b.dataset.q)));
  document.querySelector('#cf').onsubmit = e => {
    e.preventDefault();
    answer(document.querySelector('#cq').value);
  };
}

function answer(q) {
  const cw = document.querySelector('#cw');
  const cq = document.querySelector('#cq');
  cw.insertAdjacentHTML('beforeend', `<div class="msg user">${esc(q)}</div>`);
  const ql = q.toLowerCase();

  let msg = '';
  const total = state.establishments.length;
  const rests = state.establishments.filter(x => x.venue_type === 'restaurant');

  if (!total) {
    msg = 'Todavía no hay locales cargados. Pulsa "Obtener locales Barcelona" en Resumen o Datos y API.';
  } else if (/barrio|zona|sarri|galvany|santalo|santaló|gervasi/.test(ql)) {
    const breakdown = NEIGHBORHOODS.map(z => {
      const all = state.establishments.filter(x => x.neighborhood === z);
      const r = all.filter(x => x.venue_type === 'restaurant').length;
      return `${z}: ${all.length} locales (${r} restaurantes)`;
    }).join(' · ');
    msg = `Distribución actual (${total} locales totales, ${rests.length} restaurantes): ${breakdown}.`;
  } else if (/tipo|caf|bar|take|panad|local/.test(ql)) {
    const counts = Object.entries(
      state.establishments.reduce((a, x) => {
        const k = VENUE_LABELS[x.venue_type] || x.venue_type;
        a[k] = (a[k] || 0) + 1;
        return a;
      }, {})
    )
      .sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `${k}: ${v}`)
      .join(' · ');
    msg = `Desglose por tipología (${total} locales): ${counts}.`;
  } else if (/precio|menú|menu|observ/.test(ql)) {
    if (!state.products.length) {
      msg = `Hay ${total} locales registrados, pero 0 observaciones de precio todavía. Añade precios en "Datos y API" o ejecuta "Extraer precios de cartas (Web + PDF)".`;
    } else {
      const avg = state.products.reduce((s, x) => s + x.price, 0) / state.products.length;
      msg = `Hay ${state.products.length} observaciones guardadas con un precio medio de ${money(avg)}. ${range('Menús')}. ${range('Desayunos')}.`;
    }
  } else {
    const topCats = Object.entries(
      state.establishments.reduce((a, x) => {
        a[x.category] = (a[x.category] || 0) + 1;
        return a;
      }, {})
    )
      .sort((a, b) => b[1] - a[1])
      .slice(0, 6)
      .map(([k, v]) => `${k} (${v})`)
      .join(', ');
    msg = `Base de datos con ${total} locales (${rests.length} restaurantes) y ${state.products.length} observaciones de precio. Principales categorías: ${topCats}.`;
  }

  cw.insertAdjacentHTML('beforeend', `<div class="msg ai"><div class="ai">GI</div><p>${esc(msg)}</p></div>`);
  cq.value = '';
  cw.scrollTop = cw.scrollHeight;
}

function admin() {
  const syncRuns = state.stats?.sync_runs || [];
  const withWeb = state.stats?.with_website ?? state.establishments.filter(x => x.website).length;
  const withObs = state.stats?.with_observations ?? 0;
  app.innerHTML =
    head(
      'Datos, obtención oficial y API',
      `Conecta con Barcelona Open Data, extrae precios de cartas y consulta la API · ${withWeb} locales con web · ${withObs} con precios`,
      `<button class="btn" id="sync">Extraer precios de cartas (Web + PDF)</button>`
    ) +
    `<div class="grid admin-grid" style="margin-bottom:16px">
      <div class="card">
        <h3 class="section-title">Obtener todos los locales y restaurantes</h3>
        <p class="foot" style="margin:0 0 12px">Consulta e importa en SQLite el directorio oficial de restaurantes y el Censo Comercial 2024 de Sarrià–Sant Gervasi sin API keys.</p>
        <form id="fetch-form" class="form">
          <label>Proveedor de datos
            <select name="provider">
              <option value="bcn_all">Barcelona Open Data · Restaurantes + Cens Comercial 2024 (Recomendado)</option>
              <option value="bcn_restaurants">Solo Equipaments Restaurants (Ajuntament BCN)</option>
              <option value="bcn_locals">Solo Cens Comercial 2024 (Locales planta baja)</option>
              <option value="overpass">OpenStreetMap Overpass API</option>
            </select>
          </label>
          <div class="formrow">
            <label>Distrito Barcelona<input name="district" value="Sarrià-Sant Gervasi"></label>
            <label>Incluir panaderías y degustación
              <select name="include_bakeries">
                <option value="true" selected>Sí</option>
                <option value="false">No</option>
              </select>
            </label>
          </div>
          <button class="btn" id="fetch-btn">Obtener y guardar locales</button>
        </form>
        ${
          syncRuns.length
            ? `<div style="margin-top:12px;font-size:11px;color:var(--muted)">Último sync: <b>${esc(syncRuns[0].provider)}</b> · ${syncRuns[0].fetched} obtenidos (${syncRuns[0].inserted} nuevos, ${syncRuns[0].updated} actualizados) · ${esc(syncRuns[0].created_at.slice(0, 16).replace('T', ' '))}</div>`
            : ''
        }
      </div>
      <div class="card">
        <h3 class="section-title">API REST de locales y restaurantes</h3>
        <p class="foot" style="margin:0 0 8px">Endpoints listos para consultar, filtrar o exportar en JSON y CSV.</p>
        <div class="api-box">
          <div class="api-row"><code>GET /api/locals</code><a class="link-btn" href="/api/locals?limit=20" target="_blank">Abrir JSON ↗</a></div>
          <div class="api-row"><code>GET /api/restaurants</code><a class="link-btn" href="/api/restaurants?limit=20" target="_blank">Abrir JSON ↗</a></div>
          <div class="api-row"><code>GET /api/locals?format=csv</code><a class="link-btn" href="/api/locals?format=csv" target="_blank">Descargar CSV ↗</a></div>
          <div class="api-row"><code>GET /api/locals/live</code><a class="link-btn" href="/api/locals/live?limit=20" target="_blank">Consulta viva ↗</a></div>
          <div class="api-row"><code>GET /api/stats</code><a class="link-btn" href="/api/stats" target="_blank">Estadísticas ↗</a></div>
          <div class="api-row"><code>GET /api/docs</code><a class="link-btn" href="/api/docs" target="_blank">Documentación ↗</a></div>
        </div>
      </div>
    </div>
    <div class="grid admin-grid">
      <div class="card">
        <h3 class="section-title">Nuevo local o restaurante</h3>
        <form id="ef" class="form">
          <label>Nombre<input name="name" required></label>
          <div class="formrow">
            <label>Barrio<select name="neighborhood">${NEIGHBORHOODS.map(x => `<option>${x}</option>`).join('')}</select></label>
            <label>Tipo de local<select name="venue_type">${Object.entries(VENUE_LABELS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
          </div>
          <div class="formrow">
            <label>Categoría<input name="category" required placeholder="Ej. Mediterránea"></label>
            <label>Rango de precio<select name="price"><option>€</option><option selected>€€</option><option>€€€</option><option>€€€€</option></select></label>
          </div>
          <div class="formrow">
            <label>Dirección<input name="address" placeholder="C/ Santaló, 45"></label>
            <label>Teléfono<input name="phone" placeholder="93..."></label>
          </div>
          <label>Web / URL de carta pública<input name="website" placeholder="https://..."></label>
          <button class="btn">Guardar local</button>
        </form>
      </div>
      <div class="card">
        <h3 class="section-title">Nueva observación de precio</h3>
        <form id="pfm" class="form">
          <label>Producto<input name="product" required placeholder="Ej. Menú mediodía"></label>
          <label>Establecimiento<select name="establishment_id">${state.establishments.map(x => `<option value="${x.id}">${esc(x.name)} (${esc(x.neighborhood)})</option>`).join('')}</select></label>
          <div class="formrow">
            <label>Precio (€)<input name="price" type="number" min="0" step="0.01" required></label>
            <label>Categoría<input name="category" required placeholder="Menús"></label>
          </div>
          <label>Fuente<input name="source" required placeholder="Carta oficial o observación"></label>
          <div class="formrow">
            <label>URL de fuente (opcional)<input name="source_url" placeholder="https://..."></label>
            <label>Fecha observada<input name="date" type="date" required value="${new Date().toISOString().slice(0, 10)}"></label>
          </div>
          <button class="btn">Guardar observación</button>
        </form>
      </div>
    </div>
    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <h3 class="section-title">Locales guardados (${state.establishments.length})</h3>
        <input class="input" id="admin-q" placeholder="Filtrar locales guardados…" style="max-width:260px">
      </div>
      <div id="admin-list"></div>
    </div>`;

  const renderAdminList = (query = '') => {
    const q = query.trim().toLowerCase();
    const list = state.establishments
      .filter(
        x =>
          !q ||
          x.name.toLowerCase().includes(q) ||
          (x.address || '').toLowerCase().includes(q) ||
          x.neighborhood.toLowerCase().includes(q)
      )
      .slice(0, 50);
    const box = document.querySelector('#admin-list');
    box.innerHTML =
      list
        .map(
          x => `<div class="row">
            <div>
              <strong>${esc(x.name)}</strong>
              <small>${esc(VENUE_LABELS[x.venue_type] || x.venue_type)} · ${esc(x.neighborhood)} · ${esc(x.category)} · ${esc(x.price)}${x.address ? ` · ${esc(x.address)}` : ''}</small>
            </div>
            <div class="head-actions" style="margin-left:auto">
              <button class="btn alt sm edit" data-id="${x.id}">Editar</button>
              <button class="btn danger sm del" data-id="${x.id}">Eliminar</button>
            </div>
          </div>`
        )
        .join('') || '<div class="empty">Sin coincidencias.</div>';
    box.querySelectorAll('.edit').forEach(b => {
      b.onclick = () => openEditModal(state.establishments.find(x => x.id == b.dataset.id));
    });
    box.querySelectorAll('.del').forEach(b => {
      b.onclick = async () => {
        try {
          await api('/establishments/' + b.dataset.id, 'DELETE');
          await reload();
          toast('Local eliminado');
          renderAdminList(document.querySelector('#admin-q').value);
        } catch (err) {
          toast(err.message);
        }
      };
    });
  };

  renderAdminList();
  document.querySelector('#admin-q').oninput = e => renderAdminList(e.target.value);

  document.querySelector('#fetch-form').onsubmit = e => {
    e.preventDefault();
    const formData = Object.fromEntries(new FormData(e.currentTarget));
    syncBarcelonaOpenData(document.querySelector('#fetch-btn'), {
      provider: formData.provider,
      district: formData.district,
      include_bakeries: formData.include_bakeries === 'true',
    });
  };

  const syncBtn = document.querySelector('#sync');
  syncBtn.onclick = async () => {
    syncBtn.disabled = true;
    syncBtn.textContent = 'Extrayendo cartas…';
    try {
      const r = await api('/sync', 'POST', { limit: 25, only_missing: true });
      await reload();
      toast(
        `Revisados ${r.checked} locales: ${r.with_prices} con carta · ${r.saved} precios nuevos guardados`
      );
      admin();
    } catch (x) {
      toast(x.message);
      syncBtn.disabled = false;
      syncBtn.textContent = 'Extraer precios de cartas (Web + PDF)';
    }
  };

  document.querySelector('#ef').onsubmit = async e => {
    e.preventDefault();
    try {
      await api('/establishments', 'POST', Object.fromEntries(new FormData(e.currentTarget)));
      await reload();
      toast('Local guardado');
      admin();
    } catch (x) {
      toast(x.message);
    }
  };

  document.querySelector('#pfm').onsubmit = async e => {
    e.preventDefault();
    try {
      await api('/observations', 'POST', Object.fromEntries(new FormData(e.currentTarget)));
      await reload();
      toast('Observación guardada');
      admin();
    } catch (x) {
      toast(x.message);
    }
  };
}

function links() {
  document.querySelectorAll('[data-view]').forEach(x => {
    x.onclick = () => {
      view = x.dataset.view;
      go();
    };
  });
}

document.querySelectorAll('#nav button').forEach(x => {
  x.onclick = () => {
    view = x.dataset.view;
    go();
  };
});

reload()
  .then(go)
  .catch(() => {
    app.innerHTML =
      '<div class="card empty">No se pudo conectar con el servidor. Inicia la aplicación con <code>python3 server.py</code>.</div>';
  });
