/* Traditional data warehouse, star schema, OLAP and table inspection */
PAGES.warehouse = root => {
  root.innerHTML = `
    <div class="head warehouse-head">
      <div class="headgrid">
        <div>
          <div class="eyebrow">Traditional data warehouse · Docker PostgreSQL · Star Schema &amp; OLAP</div>
          <h1>From country-year records to analytical insight</h1>
          <p class="lede">A two-database PostgreSQL 16 pipeline: operational OLTP source (<code>source_db:5433</code>) extracted, transformed, and batch-loaded into a star-schema warehouse (<code>warehouse_db:5434</code>).</p>
        </div>
        <div id="dw-summary" class="stats"></div>
      </div>
    </div>
    <div class="tabs" id="dw-tabs">
      <div class="tab on" data-tab="star">Dimensional model</div>
      <div class="tab" data-tab="olap">Warehouse & OLAP</div>
      <div class="tab" data-tab="inspect">Table inspector</div>
      <div class="tab" data-tab="rules">Association mining</div>
    </div>
    <div class="pane on" id="dw-star"></div>
    <div class="pane" id="dw-olap"></div>
    <div class="pane" id="dw-inspect"></div>
    <div class="pane" id="dw-rules"></div>`;

  $$('#dw-tabs .tab', root).forEach(tab => tab.onclick = () => {
    $$('#dw-tabs .tab', root).forEach(t => t.classList.toggle('on', t === tab));
    $$('.pane', root).forEach(p => p.classList.toggle('on', p.id === 'dw-' + tab.dataset.tab));
  });

  api('warehouse/summary').then(s => {
    const lag = s.source_rows != null ? s.source_rows - s.facts : null;
    const lagNote = lag == null ? '' : lag === 0 ? ' · In sync with source_db' : ` · ${lag} new row(s) pending ETL`;
    $('#dw-summary').innerHTML = kpi('Countries', s.countries)
      + kpi('Warehouse facts', s.facts, `${s.year_min || ''}-${s.year_max || ''}${lagNote}`)
      + kpi('Source OLTP rows', s.source_rows != null ? s.source_rows : 'Offline', 'source_db · port 5433');
  }).catch(() => { $('#dw-summary').innerHTML = kpi('Warehouse', 'Unavailable', 'Start Docker warehouse_db (port 5434)'); });

  renderStar();
  renderOlap();
  renderInspector();
  renderRules();

  function renderStar() {
    $('#dw-star').innerHTML = `
      <h2 class="sec">Star Schema Dimensional Model (Docker PostgreSQL 16)</h2>
      <p class="sec-sub">One central fact table (<code>fact_health_metrics</code>) surrounded by four descriptive dimension tables in <code>warehouse_db</code> (port <code>5434</code>), fed by batch ETL from <code>source_db.raw_health_reports</code> (port <code>5433</code>).</p>
      <div class="warehouse-star">
        <div class="dw-box geo"><h3>DIM_COUNTRY</h3><ul><li class="pk">PK: country_key</li><li>iso3</li><li>country_name</li></ul></div>
        <div class="dw-box edu"><h3>DIM_REGION</h3><ul><li class="pk">PK: region_key</li><li>region_name</li></ul></div>
        <div class="dw-box fact"><h3>FACT_HEALTH_METRICS</h3><ul><li class="pk">PK: fact_id</li><li class="fk">FK: country_key → DIM_COUNTRY</li><li class="fk">FK: region_key → DIM_REGION</li><li class="fk">FK: income_key → DIM_INCOME_GROUP</li><li class="fk">FK: year_key → DIM_YEAR</li><li>&nbsp;</li><li class="measure">• life_expectancy</li><li class="measure">• infant_mortality_per_1000</li><li class="measure">• health_expenditure_per_capita_usd</li><li class="measure">• gdp_per_capita_usd</li><li class="measure">• basic_sanitation_pct (+10 more)</li></ul></div>
        <div class="dw-box emp"><h3>DIM_YEAR</h3><ul><li class="pk">PK: year_key</li><li>year</li><li>decade</li></ul></div>
        <div class="dw-box org"><h3>DIM_INCOME_GROUP</h3><ul><li class="pk">PK: income_key</li><li>income_group</li></ul></div>
      </div>`;
  }

  function renderOlap() {
    $('#dw-olap').innerHTML = `
      <div class="warehouse-surface card" style="padding:26px">
        <h2>Traditional Data Warehouse Pipeline &amp; OLAP</h2>
        <p class="sec-sub">Execute live Slice, Dice, Roll-up, and Drill-down queries against Docker <code>warehouse_db</code> (port <code>5434</code>).</p>
        <div class="ctl" style="box-shadow:none">
          <div class="fld"><label>OLAP operation</label><select id="dw-operation"><option value="slice">Slice</option><option value="rollup">Roll-up</option><option value="drilldown">Drill-down</option><option value="dice">Dice</option></select></div>
          <div class="fld"><label>Country / ISO3</label><select id="dw-iso"><option>IND</option><option>USA</option><option>GBR</option><option>RWA</option><option>CAN</option><option>BRA</option><option>JPN</option></select></div>
          <div class="fld"><label>Year</label><select id="dw-year"><option>2025</option><option selected>2023</option><option>2024</option><option>2020</option><option>2010</option><option>2000</option></select></div>
        </div>
        <p class="aside" id="dw-olap-note" style="margin-top:18px"></p>
        <div id="dw-olap-table"></div>
      </div>`;
    const run = async () => {
      const op = $('#dw-operation').value;
      $('#dw-iso').closest('.fld').style.display = (op === 'drilldown' || op === 'dice') ? '' : 'none';
      $('#dw-year').closest('.fld').style.display = op === 'slice' ? '' : 'none';
      const r = await api('warehouse/olap', { operation: op, iso3: $('#dw-iso').value, year: $('#dw-year').value });
      $('#dw-olap-note').innerHTML = `<b>${esc(r.operation)}:</b> ${esc(r.title)} — returned ${r.rows.length} rows.`;
      const cols = r.rows[0] ? Object.keys(r.rows[0]).map(k => ({ k, label: k.replace(/_/g, ' '), d: typeof r.rows[0][k] === 'number' && k !== 'year' && k !== 'decade' ? 2 : (k === 'year' || k === 'decade' ? 0 : undefined) })) : [];
      $('#dw-olap-table').innerHTML = r.rows.length ? table(cols, r.rows) : note('No observed rows matched this OLAP request.', 'warn');
    };
    ['dw-operation', 'dw-iso', 'dw-year'].forEach(id => $('#' + id).onchange = run);
    run().catch(e => $('#dw-olap-table').innerHTML = note(e.message, 'bad'));
  }

  function renderInspector() {
    $('#dw-inspect').innerHTML = `
      <h2 class="sec">Inspect Warehouse &amp; Source Tables</h2>
      <p class="sec-sub">Preview the star-schema tables in Docker <code>warehouse_db</code> (port <code>5434</code>) and the operational OLTP table in <code>source_db</code> (port <code>5433</code>).</p>
      <div class="ctl">
        <div class="fld"><label>Select table</label><select id="dw-table">
          <option value="fact_health_metrics">fact_health_metrics (warehouse_db)</option>
          <option value="dim_country">dim_country (warehouse_db)</option>
          <option value="dim_region">dim_region (warehouse_db)</option>
          <option value="dim_income_group">dim_income_group (warehouse_db)</option>
          <option value="dim_year">dim_year (warehouse_db)</option>
          <option value="raw_health_reports">raw_health_reports (source_db OLTP)</option>
        </select></div>
        <div class="fld"><label>Rows</label><select id="dw-limit"><option value="25">25</option><option value="50">50</option><option value="100">100</option></select></div>
      </div>
      <p id="dw-table-status" class="sub" style="margin:14px 0"></p>
      <div id="dw-table-preview"></div>`;
    const run = async () => {
      const r = await api('warehouse/tables', { table: $('#dw-table').value, limit: $('#dw-limit').value });
      $('#dw-table-status').textContent = `${r.table}: ${r.count.toLocaleString()} rows`;
      const intCols = new Set(['fact_id', 'report_id', 'country_key', 'region_key', 'income_key', 'year_key', 'year', 'decade']);
      const cols = r.columns.map(k => ({ k, label: k, d: typeof r.rows[0]?.[k] === 'number' ? (intCols.has(k) ? 0 : 2) : undefined }));
      $('#dw-table-preview').innerHTML = r.rows.length ? table(cols, r.rows) : note('This table has no rows.', 'warn');
    };
    ['dw-table', 'dw-limit'].forEach(id => $('#' + id).onchange = run);
    run().catch(e => $('#dw-table-preview').innerHTML = note(e.message, 'bad'));
  }

  function renderRules() {
    $('#dw-rules').innerHTML = `
      <h2 class="sec">Association Mining</h2>
      <p class="sec-sub">Apriori groups health indicators into low, mid and high terciles, then discovers co-occurring patterns.</p>
      <div class="ctl slim">
        <div class="fld"><label>From year</label><input id="ar-y0" type="number" min="${META.year_min}" max="${META.year_max}" value="2000"></div>
        <div class="fld"><label>To year</label><input id="ar-y1" type="number" min="${META.year_min}" max="${META.year_max}" value="${META.year_max}"></div>
        <div class="fld"><label>Minimum support</label><input id="ar-support" type="number" min="0.02" max="0.5" step="0.01" value="0.08"></div>
        <div class="fld"><label>Minimum confidence</label><input id="ar-conf" type="number" min="0.3" max="1" step="0.05" value="0.80"></div>
        <div class="fld"><label>Minimum lift</label><input id="ar-lift" type="number" min="1" max="3" step="0.1" value="1.3"></div>
      </div>
      <p class="aside" id="ar-status"></p>
      <div id="ar-table"></div>`;
    let timer;
    const run = async () => {
      const r = await api('disc/apriori', {
        y0: $('#ar-y0').value, y1: $('#ar-y1').value,
        support: $('#ar-support').value, conf: $('#ar-conf').value,
        lift: $('#ar-lift').value, only: 1
      });
      $('#ar-status').innerHTML = `<b>${r.itemsets}</b> frequent itemsets generated <b>${r.total || r.rules.length}</b> rules.`;
      $('#ar-table').innerHTML = r.rules.length
        ? table([{ k: 'rule', label: 'If ... then ...' }, { k: 'support', label: 'Support', d: 3 }, { k: 'confidence', label: 'Confidence', d: 3 }, { k: 'lift', label: 'Lift', d: 3 }], r.rules)
        : note('No rules passed these thresholds. Lower support, confidence or lift.', 'warn');
    };
    $$('#dw-rules input').forEach(i => i.oninput = () => { clearTimeout(timer); timer = setTimeout(run, 250); });
    run().catch(e => $('#ar-table').innerHTML = note(e.message, 'bad'));
  }
};
