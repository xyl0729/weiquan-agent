import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';

let server, createConsultation, createCaseActions;
const sid='7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const turn='30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';
const plan='41d9c001-e41f-4f0c-b93e-78ed53e59007';
const data=()=>({session_id:sid,latest_turn_id:turn,scenario_id:'deposit_deduction',plan_turn_id:plan,
  unavailable_reason:null,actions:[{order:1,text:'建议行动',status:'pending',notes:'',revision:0,updated_at:null,completed_at:null}]});
const exported=()=>({session_id:sid,latest_turn_id:turn,plan_turn_id:plan,filename:`weiquan-case-${sid}.md`,media_type:'text/markdown',content:'PRIVATE SUMMARY',generated_at:'2026-10-24T00:00:00Z'});
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
function setup(overrides={},options={}){
  const session=createConsultation({});
  session.identity.value='account';
  session.account.value={user:{id:'account-A'}};
  session.sessionId.value=sid;
  session.turns.value=[{response:{turn_id:turn,plan:{},turn_kind:'initial_plan'}}];
  const client={getSessionActions:async()=>data(),updateSessionAction:async()=>data(),getSessionExport:async()=>exported(),...overrides};
  return {session,manager:createCaseActions(session,client,options)};
}
before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  ({createConsultation}=await server.ssrLoadModule('/src/composables/useConsultation.ts'));
  ({createCaseActions}=await server.ssrLoadModule('/src/composables/useCaseActions.ts'));
});
after(async()=>await server?.close());

test('independent: account replacement clears private data synchronously',async()=>{
  const {session,manager}=setup();
  await manager.loadActions(sid);await manager.loadExport(sid);
  manager.editAction(1,{notes:'PRIVATE NOTES'});
  session.account.value={user:{id:'account-B'}};
  assert.equal(manager.actionsData.value,null);
  assert.equal(manager.exportData.value,null);
  assert.deepEqual(Object.keys(manager.localEdits),[]);
});

test('independent: new latest turn clears the export before it can be downloaded',async()=>{
  let downloads=0;
  const {session,manager}=setup({}, {downloadAdapter:()=>downloads++});
  await manager.loadExport(sid);
  session.turns.value.push({response:{turn_id:'532b1111-a111-4111-8111-111111111111',turn_kind:'fact_collection',plan:null}});
  assert.equal(manager.exportData.value,null);
  try{manager.downloadCurrentExport();}catch{}
  assert.equal(downloads,0);
});

test('independent: late export from a superseded consultation cannot reappear',async()=>{
  const slow=deferred();
  const {session,manager}=setup({getSessionExport:()=>slow.promise});
  const loading=manager.loadExport(sid);
  session.turns.value.push({response:{turn_id:'532b1111-a111-4111-8111-111111111111',turn_kind:'fact_collection',plan:null}});
  slow.resolve(exported());await loading;
  assert.equal(manager.exportData.value,null);
  assert.equal(manager.exportLoading.value,false);
});

test('independent: explicit reset invalidates an already in flight load',async()=>{
  const slow=deferred();
  const {manager}=setup({getSessionActions:()=>slow.promise});
  const loading=manager.loadActions(sid);
  manager.resetAll();slow.resolve(data());await loading;
  assert.equal(manager.actionsData.value,null);
});

test('independent: saving another row must not silently clear edits made during the request',async()=>{
  const slow=deferred();
  const {manager}=setup({updateSessionAction:()=>slow.promise});
  await manager.loadActions(sid);manager.editAction(1,{notes:'first draft'});
  const saving=manager.saveAction(1);
  manager.editAction(1,{notes:'newer draft typed while saving'});
  const result=data();result.actions[0]={...result.actions[0],notes:'first draft',revision:1};
  slow.resolve(result);await saving;
  assert.equal(manager.localEdits[1].notes,'newer draft typed while saving');
  assert.equal(manager.localEdits[1].modified,true);
});

test('independent: a failed post-save refresh keeps the acknowledged save successful',async()=>{
  let calls=0;
  const saved=data();saved.actions[0]={...saved.actions[0],notes:'saved notes',revision:1};
  const {manager}=setup({getSessionActions:async()=>{if(++calls>1)throw Error('offline');return data();},updateSessionAction:async()=>saved});
  await manager.loadActions(sid);manager.editAction(1,{notes:'saved notes'});
  await manager.saveAction(1);
  assert.equal(manager.actionsData.value.actions[0].revision,1);
  assert.equal(manager.actionsError.value,'');
  assert.ok(manager.actionsSaveNotice.value);
});

test('independent: a late action load cannot revive a plan after fact correction',async()=>{
  const slow=deferred();
  const {session,manager}=setup({getSessionActions:()=>slow.promise});
  const loading=manager.loadActions(sid);
  session.turns.value.push({response:{turn_id:'532b1111-a111-4111-8111-111111111111',turn_kind:'fact_collection',plan:null}});
  slow.resolve(data());await loading;
  assert.equal(manager.actionsData.value,null);
  assert.equal(manager.actionsLoading.value,false);
  assert.deepEqual(Object.keys(manager.localEdits),[]);
});

test('independent: a late save cannot restore old progress to a new plan',async()=>{
  const slow=deferred();
  const {session,manager}=setup({updateSessionAction:()=>slow.promise});
  await manager.loadActions(sid);manager.editAction(1,{notes:'OLD PLAN NOTES'});
  const saving=manager.saveAction(1);
  session.turns.value.push({response:{turn_id:'532b1111-a111-4111-8111-111111111111',turn_kind:'plan_update',plan:{actions:['NEW STEP']}}});
  const saved=data();saved.actions[0]={...saved.actions[0],notes:'OLD PLAN NOTES',revision:1};
  slow.resolve(saved);await saving;
  assert.equal(manager.actionsData.value,null);
  assert.deepEqual(Object.keys(manager.localEdits),[]);
  assert.equal(manager.actionsSavingOrder.value,null);
});

test('independent: an action conflict asks to review records rather than resubmit a consultation',async()=>{
  const {manager}=setup({updateSessionAction:async()=>{
    throw Object.assign(Error('Conflict'),{status:409,code:'consultation_conflict',userMessage:'这条咨询刚刚有了更新，请重新提交本次追问。'});
  }});
  await manager.loadActions(sid);manager.editAction(1,{notes:'KEEP THIS UNSAVED EDIT'});
  await assert.rejects(manager.saveAction(1));
  assert.match(manager.actionsError.value,/刷新|核对/);
  assert.doesNotMatch(manager.actionsError.value,/重新提交.*追问/);
  assert.equal(manager.localEdits[1].notes,'KEEP THIS UNSAVED EDIT');
});
