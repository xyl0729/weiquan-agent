import assert from 'node:assert/strict';
import {before,after,test} from 'node:test';
import {createServer} from 'vite';
let server,http,createConsultation,createLetterDraft;
const sid='7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const tid='30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';
const plan='41d9c001-e41f-4f0c-b93e-78ed53e59007';
const response=()=>({session_id:sid,latest_turn_id:tid,active_plan_turn_id:plan,plan_turn_id:plan,is_current:true,
  unavailable_reason:null,source_text:'原方案正文',required_before_send:['核对凭据'],
  draft:{title:'协商沟通函',body:'个人正文',revision:0,updated_at:null},saved_drafts:[]});
const payload=()=>({expected_latest_turn_id:tid,plan_turn_id:plan,expected_revision:0,title:'协商稿',body:'本人编辑内容'});
before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  http=await server.ssrLoadModule('/src/api/http.js');
  ({createConsultation}=await server.ssrLoadModule('/src/composables/useConsultation.ts'));
  ({createLetterDraft}=await server.ssrLoadModule('/src/composables/useLetterDraft.ts'));
});
after(async()=>await server?.close());

test('independent letter API: historical GET uses an explicit UUID query and no extra write',async()=>{
  assert.equal(typeof http.getSessionLetter,'function');
  const original=globalThis.fetch;const calls=[];
  try{
    globalThis.fetch=async(url,options)=>{calls.push([url,options]);return new Response(JSON.stringify(response()),{headers:{'Content-Type':'application/json'}});};
    await http.getSessionLetter(sid,plan);
    assert.equal(calls.length,1);
    assert.equal(calls[0][0],`/api/sessions/${sid}/letter?plan_turn_id=${plan}`);
    assert.equal(calls[0][1].method??'GET','GET');
    assert.equal(calls[0][1].cache,'no-store');
  }finally{globalThis.fetch=original;}
});

test('independent letter API: invalid user input never reaches fetch',async()=>{
  assert.equal(typeof http.saveSessionLetter,'function');
  const original=globalThis.fetch;let calls=0;
  try{
    globalThis.fetch=async()=>{calls++;throw Error('Must validate before network');};
    for(const change of [{title:''},{title:'   '},{title:'x'.repeat(81)},{title:null},{body:''},
      {body:' \n '},{body:false},{body:'x'.repeat(12001)},{expected_revision:true},{expected_revision:-1},
      {plan_turn_id:'invalid'},{expected_latest_turn_id:'invalid'}]){
      await assert.rejects(()=>http.saveSessionLetter(sid,{...payload(),...change}));
    }
    await assert.rejects(()=>http.getSessionLetter('invalid',plan));
    await assert.rejects(()=>http.getSessionLetter(sid,'../../other'));
    assert.equal(calls,0);
  }finally{globalThis.fetch=original;}
});

test('independent letter API: malformed response does not become editable user content',async()=>{
  assert.equal(typeof http.getSessionLetter,'function');
  const original=globalThis.fetch;
  try{
    for(const change of [{is_current:'yes'},{draft:{title:'title',body:33,revision:0,updated_at:null}},
      {source_text:{}},{saved_drafts:[{plan_turn_id:plan,title:'历史稿',revision:0,updated_at:'2026-10-24T00:00:00Z',is_current:false}]}]){
      globalThis.fetch=async()=>new Response(JSON.stringify({...response(),...change}),{headers:{'Content-Type':'application/json'}});
      await assert.rejects(()=>http.getSessionLetter(sid));
    }
  }finally{globalThis.fetch=original;}
});

function deferred(){let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};}
function setup(overrides={},options={}){
  const session=createConsultation({});session.identity.value='account';session.account.value={user:{id:'A'}};
  session.sessionId.value=sid;
  session.turns.value=[{response:{turn_id:plan,turn_kind:'initial_plan',plan:{actions:[]}}},{response:{turn_id:tid,turn_kind:'followup_answer',plan:null}}];
  const client={getSessionLetter:async()=>response(),saveSessionLetter:async()=>({...response(),draft:{...response().draft,revision:1,updated_at:'2026-10-24T00:00:00Z'}}),...overrides};
  return {session,manager:createLetterDraft(session,client,options)};
}

test('independent letter: identity replacement clears sensitive state synchronously',async()=>{
  const {session,manager}=setup();await manager.loadLetter(sid);manager.localBody.value='PRIVATE UNSAVED';
  session.account.value={user:{id:'B'}};
  assert.equal(manager.letterData.value,null);assert.equal(manager.localBody.value,'');assert.equal(manager.localTitle.value,'');
});

test('independent letter: late load after a fact correction cannot revive the old draft',async()=>{
  const pending=deferred();const {session,manager}=setup({getSessionLetter:()=>pending.promise});
  const load=manager.loadLetter(sid);
  session.turns.value.push({response:{turn_id:'532b1111-a111-4111-8111-111111111111',turn_kind:'fact_collection',plan:null}});
  pending.resolve(response());await load;
  assert.equal(manager.letterData.value,null);assert.equal(manager.localBody.value,'');assert.equal(manager.letterLoading.value,false);
});

test('independent letter: a save acknowledgement uses no secondary GET and retains newer typing',async()=>{
  const pending=deferred();let loads=0;
  const {manager}=setup({getSessionLetter:async()=>{loads++;return response();},saveSessionLetter:()=>pending.promise});
  await manager.loadLetter(sid);manager.localBody.value='SENT';const save=manager.saveLetter();
  manager.localBody.value='NEWER UNSAVED';
  pending.resolve({...response(),draft:{...response().draft,body:'SENT',revision:1,updated_at:'2026-10-24T00:00:00Z'}});
  await save;
  assert.equal(loads,1);assert.equal(manager.localBody.value,'NEWER UNSAVED');assert.equal(manager.isDirty.value,true);
});

test('independent letter: 409 preserves edits and gives a document-specific instruction',async()=>{
  const {manager}=setup({saveSessionLetter:async()=>{throw Object.assign(Error('Conflict'),{status:409,userMessage:'请重新提交追问。'});}});
  await manager.loadLetter(sid);manager.localBody.value='KEEP EDIT';await assert.rejects(manager.saveLetter());
  assert.equal(manager.localBody.value,'KEEP EDIT');assert.equal(manager.isDirty.value,true);
  assert.match(manager.saveError.value,/刷新|核对/);assert.doesNotMatch(manager.saveError.value,/重新提交.*追问/);
});

test('independent letter: a late active-plan save must not replace a selected historical draft',async()=>{
  const pending=deferred();const old='532b1111-a111-4111-8111-111111111111';
  const historical={...response(),plan_turn_id:old,is_current:false,unavailable_reason:'历史草稿，尚未按新案情核对',draft:{...response().draft,body:'HISTORICAL',revision:1,updated_at:'2026-10-24T00:00:00Z'}};
  const {manager}=setup({getSessionLetter:async(_sid,id)=>id?historical:response(),saveSessionLetter:()=>pending.promise});
  await manager.loadLetter(sid);manager.localBody.value='SENT';const save=manager.saveLetter();
  await manager.selectDraft(old);
  pending.resolve({...response(),draft:{...response().draft,body:'SENT',revision:1,updated_at:'2026-10-24T00:00:00Z'}});await save;
  assert.equal(manager.letterData.value.plan_turn_id,old);assert.equal(manager.localBody.value,'HISTORICAL');
  assert.equal(manager.letterSaving.value,false);
});

test('independent letter: refreshing the same draft keeps unsaved edits for comparison',async()=>{
  let n=0;const {manager}=setup({getSessionLetter:async()=>({...response(),draft:{...response().draft,revision:++n,body:n===1?'ORIGINAL':'OTHER DEVICE EDIT',updated_at:'2026-10-24T00:00:00Z'}})});
  await manager.loadLetter(sid);manager.localBody.value='MY UNSAVED EDIT';await manager.retryLoad();
  assert.equal(manager.localBody.value,'MY UNSAVED EDIT');assert.equal(manager.serverBody.value,'OTHER DEVICE EDIT');
  assert.equal(manager.isDirty.value,true);assert.equal(manager.letterData.value.draft.revision,2);
});

test('independent letter: historical copy/download is explicit and carries the historical warning',async()=>{
  let downloads=0;let blob;let copied='';
  const historical={...response(),is_current:false,active_plan_turn_id:null,unavailable_reason:'历史草稿',draft:{...response().draft,revision:1,updated_at:'2026-10-24T00:00:00Z'}};
  const {manager}=setup({getSessionLetter:async()=>historical},{downloadAdapter:b=>{downloads++;blob=b;},clipboardAdapter:async text=>{copied=text;return true;},uuidGenerator:()=> '../../unsafe.txt'});
  await manager.loadLetter(sid,plan);assert.equal(downloads,0);
  await assert.rejects(manager.saveLetter());manager.downloadTxt();await manager.copyBody();
  assert.equal(downloads,1);assert.match(await blob.text(),/历史草稿.*新案情/);
  assert.ok(copied.startsWith('个人正文'));assert.match(copied,/历史草稿.*新案情/);
  assert.match(copied,/不代表事实已核实或律师审查通过/);
});

test('independent letter: a clean draft refresh adopts another device update without inventing local edits',async()=>{
  let n=0;const {manager}=setup({getSessionLetter:async()=>({...response(),draft:{...response().draft,revision:++n,body:n===1?'ORIGINAL':'REMOTE NEW TEXT',updated_at:'2026-10-24T00:00:00Z'}})});
  await manager.loadLetter(sid);assert.equal(manager.isDirty.value,false);
  await manager.retryLoad();
  assert.equal(manager.localBody.value,'REMOTE NEW TEXT');assert.equal(manager.isDirty.value,false);
});

test('independent letter: typing during a refresh remains visible when the remote response arrives',async()=>{
  const pending=deferred();let loads=0;
  const {manager}=setup({getSessionLetter:()=>++loads===1?Promise.resolve(response()):pending.promise});
  await manager.loadLetter(sid);
  const refresh=manager.retryLoad();manager.localBody.value='TYPED WHILE REFRESHING';
  pending.resolve({...response(),draft:{...response().draft,body:'REMOTE REVISION',revision:2,updated_at:'2026-10-24T00:00:00Z'}});
  await refresh;
  assert.equal(manager.localBody.value,'TYPED WHILE REFRESHING');
  assert.equal(manager.serverBody.value,'REMOTE REVISION');assert.equal(manager.isDirty.value,true);
});
