// Real Chromium, UI submission, HTTP DTOs and visible cells. No response replacement.
import {createRequire} from 'node:module';
import {readFile, writeFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import path from 'node:path';
const require = createRequire(path.join(process.cwd(), 'web/package.json'));
const {chromium, expect: baseExpect} = require('@playwright/test');
assert.equal(require('@playwright/test/package.json').version,'1.63.0');
const input = JSON.parse(await readFile(process.env.CONTRACTBI_EXECUTION_INPUT, 'utf8'));
const expect = baseExpect.configure({timeout:input.ui_ready_timeout_ms});
const session = JSON.parse(await readFile(process.env.CONTRACTBI_EXECUTION_SESSION, 'utf8'));
const secretValues = [...session.cookies.map(c=>c.value), ...Object.values(session.headers)];
const safeText = value => secretValues.reduce((text,secret)=>secret?text.split(secret).join('[REDACTED]'):text,String(value));
const browser = await chromium.launch({headless:true, timeout:input.ui_ready_timeout_ms});
assert.equal(browser.version(),'153.0.8010.12');
const context = await browser.newContext({baseURL:input.base_url,serviceWorkers:'block'});
const errors = [], queries = [], requests = [], terminalTransportObservations = [], jobObservations = [];
try {
  await context.addCookies(session.cookies); await context.setExtraHTTPHeaders(session.headers);
  await context.tracing.start({screenshots:true,snapshots:false,sources:false});
  const page = await context.newPage(); page.setDefaultTimeout(input.ui_ready_timeout_ms);
  page.on('pageerror', e => errors.push(safeText(e.message)));
  page.on('request', r => requests.push(new URL(r.url()).origin));
  await page.goto('/'); await page.getByRole('button',{name:'EN',exact:true}).click();
  await page.getByLabel('Workspace ID',{exact:true}).fill('w_demo');
  await page.getByLabel('Catalog release ID',{exact:true}).fill(input.release);
  await page.getByRole('button',{name:'Connect',exact:true}).click();
  await expect(page.getByText('Ready',{exact:true})).toBeVisible();
  const base = '/api/v1/workspaces/w_demo';
  async function get(suffix) { const r = await page.request.get(base+suffix,{timeout:10000}); assert.equal(r.status(),200); return r.json(); }
  const catalog = await get('/catalog/releases/'+input.release);
  // An untrusted origin must be refused by the API before a query is queued.
  const refused = await page.request.post(base+'/requests', {
    headers:{Origin:'http://example.invalid','Idempotency-Key':'origin_control'},data:input.refusal_body});
  assert.equal(refused.status(),403);
  assert.equal((await refused.json()).error.code,'access_denied');
  for (const [id, oracle] of Object.entries(input.questions)) {
    const q = oracle.proposal;
    await page.getByLabel('Metric',{exact:true}).selectOption(q.metric_ids[0]);
    await page.getByLabel('Operator',{exact:true}).selectOption(q.operator);
    await page.getByLabel('Display',{exact:true}).selectOption(id==='Q13'?'table':q.display);
    await page.getByLabel('Output',{exact:true}).selectOption('both');
    for (const d of catalog.dimensions) await page.getByRole('checkbox',{name:d.label,exact:true}).setChecked(q.dimension_ids.includes(d.dimension_id));
    await page.getByLabel('Time dimension',{exact:true}).selectOption(q.time?.field_dimension_id??'');
    await page.getByLabel('Start',{exact:true}).fill(q.time?.start??'');
    await page.getByLabel('End',{exact:true}).fill(q.time?.end??'');
    await page.getByLabel('Timezone',{exact:true}).fill(q.time?.timezone??'UTC');
    const details = page.locator('details').filter({has:page.getByText('Exact dimension filter',{exact:true})});
    if (await details.getAttribute('open')===null) await page.getByText('Exact dimension filter',{exact:true}).click();
    await page.getByLabel('Filter dimension',{exact:true}).selectOption(q.filters[0]?.dimension_id??'');
    await page.getByLabel('String value',{exact:true}).fill(String(q.filters[0]?.value.value??''));
    const response = page.waitForResponse(r => r.request().method()==='POST'&&r.url().endsWith('/requests'));
    await page.getByRole('button',{name:'Run query',exact:true}).click();
    const submitted = await response; assert.equal(submitted.status(),202);
    let job = await submitted.json();
    const acceptedJobId = job.object_id;
    jobObservations.push(job);
    await expect.poll(async()=>{
      try {job=await get('/jobs/'+acceptedJobId);}
      catch(error) {
        // A reset during a read observes no state. Keep observing the same
        // accepted job within this deadline; never resubmit or retry a query.
        if(!String(error.message).includes('read ECONNRESET'))throw error;
        terminalTransportObservations.push({job_id:acceptedJobId,error:'ECONNRESET',read_only:true});
        return false;
      }
      jobObservations.push(job);
      assert.equal(job.object_id,acceptedJobId);
      return ['completed','failed','cancelled','interrupted'].includes(job.state);
    },
      {timeout:60000+input.query_timeout_ms+10000}).toBeTruthy();
    assert.equal(job.state,'completed',job.error?.code); assert.equal(job.outcome,'answered');
    const result = await get('/results/'+job.outputs.result_ids[0]);
    const facts = await get('/facts/'+job.outputs.fact_set_id);
    const view = await get('/dashboards/'+job.outputs.document_id);
    const truncated = input.limit < oracle.expected_rows.length;
    assert.deepEqual(result.rows,oracle.expected_rows.slice(0,input.limit));
    assert.deepEqual(result.columns,oracle.expected_columns);
    assert.equal(result.completeness.status,truncated?'truncated':oracle.completeness.status);
    if (!truncated) {assert.deepEqual(result.completeness,oracle.completeness);assert.deepEqual(result.cell_quality,oracle.cell_quality);}
    assert.equal(facts.result_id,result.object_id); assert.deepEqual(facts.completeness,result.completeness);
    assert.equal(facts.facts.length,id==='Q13'?result.rows.length:0);
    assert.equal(new Set(facts.facts.map(f=>f.row_index+':'+f.field_id)).size,facts.facts.length);
    assert.deepEqual(view.results[0],result); assert.deepEqual(view.facts[0],facts);
    for (const widget of view.version.document_snapshot.widgets) for (const binding of widget.bindings)
      assert.ok(result.columns.some(c=>c.field_id===binding.field_id));
    for (const fact of facts.facts) {
      const col=result.columns.findIndex(c=>c.field_id===fact.field_id);assert.ok(col>=0);
      assert.equal(fact.value,result.rows[fact.row_index][col]);assert.equal(fact.unit,result.columns[col].unit);
      assert.equal(result.cell_quality.find(c=>c.row_index===fact.row_index&&c.field_id===fact.field_id).status,'complete');
    }
    await expect(page.getByTestId('completeness')).toContainText(truncated?'Truncated':id==='Q12'?'Incomplete':'Complete');
    if (id==='Q13') {
      const table=page.getByTestId('renderer-table');await expect(table).toBeVisible();
      assert.deepEqual(await table.locator('tbody tr').evaluateAll(rows=>rows.map(r=>Array.from(r.querySelectorAll('td'),c=>c.textContent))),result.rows);
      for (const col of result.columns) if (col.unit) await expect(table.locator('thead')).toContainText(col.unit);
    } else {
      await expect(page.getByTestId('renderer-number').locator('strong')).toHaveText('—');
      assert.deepEqual(facts.facts,[]);await expect(page.getByTestId('renderer-number')).not.toContainText('0.00');
    }
    queries.push({question:id,job,result,facts,view});
  }
  assert.deepEqual(errors,[]);assert.ok(requests.every(origin=>origin===input.base_url));
  await page.screenshot({path:process.env.CONTRACTBI_EXECUTION_SCREEN,fullPage:true});
  await writeFile(process.env.CONTRACTBI_EXECUTION_OUTPUT,JSON.stringify({queries,errors,request_origins:[...new Set(requests)],
    terminal_transport_observations:terminalTransportObservations,job_observations:jobObservations,
    origin_refusal_status:refused.status(),real_browser:true,playwright_version:'1.63.0',chromium_version:browser.version(),route_response_replacements:0},null,2),{mode:0o600});
} catch(error) {
  await writeFile(process.env.CONTRACTBI_EXECUTION_OUTPUT,JSON.stringify({status:'FAIL',error_type:error.name,
    error_message:safeText(error.message),job_observations:jobObservations,
    terminal_transport_observations:terminalTransportObservations,
    route_response_replacements:0,real_browser:true},null,2),{mode:0o600});
  // A fresh Error has no raw Playwright request-log fields attached.
  throw new Error(safeText(error.message));
} finally {
  await context.tracing.stop({path:process.env.CONTRACTBI_EXECUTION_TRACE});
  await context.close();await browser.close();
}
