import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { effectScope, ref } from 'vue';

let server, api, createCaseOverview;
const uuid = '41d9c000-e41f-4f0c-b93e-78ed53e59007';
const response = () => ({today:'2026-10-26',notice:'用户自定事项',total:1,offset:0,limit:20,
  summary:{cases:1,overdue:0,today:1,upcoming:0,missing_evidence:0},items:[{
    session_id:uuid,title:'本人的案件',archived:false,updated_at:'2026-10-26T00:00:00Z',
    reminders:[{id:uuid,title:'回访',date:'2026-10-26',done:false}],missing_evidence:[]}]});
before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  api=await server.ssrLoadModule('/src/api/case-overview.ts');
  ({createCaseOverview}=await server.ssrLoadModule('/src/composables/useCaseOverview.ts'));
});
after(async()=>{await server?.close();});
const settle=()=>new Promise(resolve=>setImmediate(resolve));

test('overview rejects impossible dates, completed reminders and oversized arrays instead of truncating',()=>{
  for(const edit of [
    x=>x.items[0].reminders[0].date='2026-02-30',
    x=>x.items[0].reminders[0].done=true,
    x=>x.items[0].reminders=Array.from({length:51},()=>structuredClone(x.items[0].reminders[0])),
    x=>x.limit=51,
    x=>x.items[0].title='x'.repeat(81),
  ]){
    const value=response();edit(value);
    assert.throws(()=>api.validateCaseOverviewResponse(value));
  }
});

test('identity change clears old data and defeats an uncancellable late response',async()=>{
  const session={identity:ref('registered'),account:ref({user:{id:uuid}})};
  let resolve;const scope=effectScope();let model;
  scope.run(()=>{model=createCaseOverview(session,{getCaseOverview:()=>new Promise(r=>{resolve=r;})});});
  const loading=model.load();session.account.value={user:{id:'41d9c001-e41f-4f0c-b93e-78ed53e59007'}};
  resolve(response());await loading;
  assert.equal(model.data.value,null);assert.equal(model.loading.value,false);
  scope.stop();
});

test('scope disposal aborts the fetch and ignores its late success',async()=>{
  const session={identity:ref('local'),account:ref(null)};
  let resolve,signal;const scope=effectScope();let model;
  scope.run(()=>{model=createCaseOverview(session,{getCaseOverview:(_q,s)=>{signal=s;return new Promise(r=>{resolve=r;});}});});
  const loading=model.load();scope.stop();assert.equal(signal.aborted,true);
  resolve(response());await loading;assert.equal(model.data.value,null);
});

test('refresh clamps a removed last page and refetches the surviving page',async()=>{
  const session={identity:ref('local'),account:ref(null)};
  let shrunk=false;const queries=[];const scope=effectScope();let model;
  scope.run(()=>{model=createCaseOverview(session,{getCaseOverview:async q=>{
    queries.push(q.offset);const x=response();x.total=shrunk?1:21;x.summary.cases=x.total;x.offset=q.offset;
    if(shrunk&&q.offset>0)x.items=[];return x;
  }});});
  await model.load();model.lastPage();await settle();assert.equal(model.currentPage.value,2);
  shrunk=true;model.refresh();await settle();await settle();
  assert.equal(model.currentPage.value,1);assert.equal(queries.at(-1),0);assert.equal(model.items.value.length,1);
  scope.stop();
});

test('failed scope change clears the previous range statistics',async()=>{
  const session={identity:ref('local'),account:ref(null)};
  let fail=false;const scope=effectScope();let model;
  scope.run(()=>{model=createCaseOverview(session,{getCaseOverview:async()=>{
    if(fail)throw new Error('offline');return response();
  }});});
  await model.load();assert.equal(model.summary.value.cases,1);
  fail=true;model.setScope('archived');await settle();
  assert.equal(model.summary.value,null);assert.equal(model.total.value,0);assert.equal(model.notice.value,'');
  scope.stop();
});
