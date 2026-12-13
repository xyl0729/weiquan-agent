import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';

let server, createConsultation, createCaseWorkbench, validateDocumentSeedResponse, reviewContract;
const sid='7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const turn='30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';
const eid='41d9c001-e41f-4f0c-b93e-78ed53e59007';
const evidence=()=>({id:eid,name:'付款凭证',purpose:'证明付款',status:'missing',attachment_id:null,notes:''});
const data=()=>({session_id:sid,latest_turn_id:turn,revision:0,evidence:[evidence()],reminders:[],versions:[],updated_at:null});
const handoff=(content='PRIVATE')=>({filename:'handoff.md',media_type:'text/markdown',content,notice:'请检查敏感内容'});
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
function setup(overrides={},options={}){
  const session=createConsultation({});
  session.identity.value='account'; session.account.value={user:{id:'account-A'}};
  session.sessionId.value=sid;
  session.turns.value=[{response:{turn_id:turn,plan:{},turn_kind:'initial_plan'}}];
  const client={getWorkbench:async()=>data(),updateWorkbench:async()=>data(),
    getHandoff:async()=>handoff(),getRemindersCalendar:async()=>({content:'calendar',filename:'reminders.ics',media_type:'text/calendar'}),...overrides};
  return {session,manager:createCaseWorkbench(session,client,options)};
}
before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  ({createConsultation}=await server.ssrLoadModule('/src/composables/useConsultation.ts'));
  ({createCaseWorkbench}=await server.ssrLoadModule('/src/composables/useCaseWorkbench.ts'));
  ({validateDocumentSeedResponse,reviewContract}=await server.ssrLoadModule('/src/api/workbench.ts'));
});
after(async()=>await server?.close());

test('document seed accepts the real string contract including no confirmed facts',()=>{
  for(const facts of ['', '已确认金额：300']){
    assert.equal(validateDocumentSeedResponse({session_id:sid,latest_turn_id:turn,facts,notice:'核对后使用'}).facts,facts);
  }
});

test('a late calendar cannot download after switching accounts',async()=>{
  const slow=deferred(); let downloads=0;
  const {session,manager}=setup({getRemindersCalendar:()=>slow.promise},{downloadAdapter:()=>downloads++});
  const running=manager.downloadCalendar();
  session.account.value={user:{id:'account-B'}};
  slow.resolve({content:'OLD PRIVATE TITLE',filename:'private.ics',media_type:'text/calendar'});
  await running;
  assert.equal(downloads,0); assert.equal(manager.saveNotice.value,'');
});

test('failed redaction reload cannot leave an unredacted download available',async()=>{
  let calls=0,downloads=0;
  const {manager}=setup({getHandoff:async()=>{if(++calls===1)return handoff('13812345678');throw new Error('offline');}},
    {downloadAdapter:()=>downloads++});
  await manager.loadHandoff(false);
  assert.ok(manager.handoffData.value);
  await manager.loadHandoff(true);
  assert.equal(manager.handoffData.value,null);
  assert.equal(manager.downloadHandoff(),false); assert.equal(downloads,0);
});

test('saving a snapshot does not silently lose edits typed during the request',async()=>{
  const slow=deferred();
  const {manager}=setup({updateWorkbench:()=>slow.promise});
  await manager.loadWorkbench(sid);
  manager.updateEvidence(eid,{name:'first edit'});
  const running=manager.saveWorkbench();
  manager.updateEvidence(eid,{name:'newer edit'});
  const accepted=data();accepted.revision=1;accepted.evidence[0].name='first edit';
  slow.resolve(accepted);await running;
  assert.equal(manager.localEvidence.value[0].name,'newer edit');
  assert.equal(manager.isDirty.value,true);
});

test('identity change clears workbench and handoff before stale responses settle',async()=>{
  const slow=deferred();
  const {session,manager}=setup({getHandoff:()=>slow.promise});
  await manager.loadWorkbench(sid); const running=manager.loadHandoff();
  session.account.value={user:{id:'account-B'}};
  assert.equal(manager.workbenchData.value,null);assert.equal(manager.handoffData.value,null);
  slow.resolve(handoff('OLD PRIVATE'));await running;
  assert.equal(manager.handoffData.value,null);
});

test('closing or explicitly resetting cancels a delayed calendar download',async()=>{
  const slow=deferred();let downloads=0;
  const {manager}=setup({getRemindersCalendar:()=>slow.promise},{downloadAdapter:()=>downloads++});
  const running=manager.downloadCalendar();manager.resetAll();
  slow.resolve({content:'OLD',filename:'old.ics',media_type:'text/calendar'});await running;
  assert.equal(downloads,0);
});

test('a new consultation turn invalidates a cached handoff before download',async()=>{
  const {session,manager}=setup();
  await manager.loadWorkbench(sid);await manager.loadHandoff(false);
  session.turns.value.push({response:{turn_id:'532b1111-a111-4111-8111-111111111111',turn_kind:'fact_collection',plan:null}});
  assert.equal(manager.handoffData.value,null);
  assert.equal(manager.downloadHandoff(),false);
});

test('saved evidence changes invalidate the previous handoff snapshot',async()=>{
  const updated=data();updated.revision=1;updated.evidence[0].notes='新补充的办理线索';
  const {manager}=setup({updateWorkbench:async()=>updated});
  await manager.loadWorkbench(sid);await manager.loadHandoff();
  manager.updateEvidence(eid,{notes:updated.evidence[0].notes});await manager.saveWorkbench();
  assert.equal(manager.handoffData.value,null);
});

for (const type of ['evidence','reminders']) {
  test(`deleting ${type} during save must not resurrect the submitted item`,async()=>{
    const slow=deferred();
    const initial=data();
    initial.reminders=[{id:eid,title:'回访',date:'2026-12-01',done:false}];
    const {manager}=setup({getWorkbench:async()=>structuredClone(initial),updateWorkbench:()=>slow.promise});
    await manager.loadWorkbench(sid);
    manager.updateEvidence(eid,{notes:'触发保存'});
    const running=manager.saveWorkbench();
    if(type==='evidence')manager.removeEvidence(eid);else manager.removeReminder(eid);
    const accepted=structuredClone(initial);accepted.revision=1;accepted.evidence[0].notes='触发保存';
    slow.resolve(accepted);await running;
    assert.equal((type==='evidence'?manager.localEvidence:manager.localReminders).value.length,0);
    assert.equal(manager.isDirty.value,true);
  });
}

test('a handoff response from before a successful save cannot restore the old export',async()=>{
  const slow=deferred();const updated=data();updated.revision=1;updated.evidence[0].notes='new record';
  const {manager}=setup({getHandoff:()=>slow.promise,updateWorkbench:async()=>updated});
  await manager.loadWorkbench(sid);
  const running=manager.loadHandoff();
  manager.updateEvidence(eid,{notes:'new record'});await manager.saveWorkbench();
  slow.resolve(handoff('OLD RECORD'));await running;
  assert.equal(manager.handoffData.value,null);
  assert.equal(manager.handoffLoading.value,false);
});

test('contract review uses the actual backend route and preserves original text',async()=>{
  const original=globalThis.fetch;const requests=[];
  globalThis.fetch=async(path,options)=>{
    requests.push({path,body:JSON.parse(options.body)});
    return new Response(JSON.stringify({notice:'本地规则',sources:[]}),{status:200});
  };
  try {
    await reviewContract({text:'任何情况下概不退款。'});
    assert.equal(requests.length,1);
    assert.equal(requests[0].path,'/api/tools/contracts/review');
    assert.equal(requests[0].body.text,'任何情况下概不退款。');
  }finally{globalThis.fetch=original;}
});

test('late conflict-baseline refresh cannot reintroduce a previous account workbench',async()=>{
  const slow=deferred();let calls=0;
  const {session,manager}=setup({getWorkbench:()=>++calls===1?Promise.resolve(data()):slow.promise});
  await manager.loadWorkbench(sid);
  const running=manager.refreshBaselineRetainingEdits();
  session.account.value={user:{id:'account-B'}};
  assert.equal(manager.workbenchData.value,null);
  slow.resolve(data());await running;
  assert.equal(manager.workbenchData.value,null);
  assert.equal(manager.localEvidence.value.length,0);
});
