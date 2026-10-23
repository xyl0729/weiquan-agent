import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { nextTick } from 'vue';

let server, createConsultation, createCaseManager;
const response = JSON.parse(await readFile(new URL('../src/preview/fixtures/initial_plan.json', import.meta.url), 'utf8')).response;
const sid = response.session_id;
const otherSid = '22222222-2222-4222-8222-222222222222';
const summary = {session_id:sid, title:'PRIVATE OLD OWNER CASE', scenario_id:'deposit_deduction', status:'ready', pinned:false, archived:false, metadata_revision:0, created_at:'2026-10-23T00:00:00Z',updated_at:'2026-10-23T00:00:00Z',expires_at:'2026-11-23T00:00:00Z'};
const facts = {session_id:sid, scenario_id:'deposit_deduction',latest_turn_id:response.turn_id,fields:[{key:'withheld_amount',label:'扣款金额',type:'number',value:500,options:[],required:true,review_state:'unconfirmed',source_turn_id:response.turn_id,source_excerpt:'用户陈述',attachment_ids:[]}]};
function deferred() {let resolve; const promise=new Promise(r=>{resolve=r;});return {promise,resolve};}

before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  ({createConsultation}=await server.ssrLoadModule('/src/composables/useConsultation.ts'));
  ({createCaseManager}=await server.ssrLoadModule('/src/composables/useCaseManagement.ts'));
});
after(async()=>{await server?.close();});

async function sessionState() {
  const session=createConsultation({getRuntimeConfig:async()=>({identity_mode:'local_full_test'}),getPrivacyPolicy:async()=>({version:'test',text:'test'}),listSessions:async()=>({sessions:[summary]}),clearCsrfToken(){}});
  await session.initialize();
  session.sessionId.value=sid;
  session.draft.value='PRIVATE OLD CASE DRAFT';
  return session;
}

test('late case search cannot restore a previous identity history after logout',async()=>{
  const session=await sessionState();
  const pending=deferred();
  const manager=createCaseManager(session,{listSessions:()=>pending.promise});
  manager.searchQuery.value='private';
  const search=manager.search('private');
  session.identity.value='guest';session.sessionId.value=null;session.sessions.value=[];
  await nextTick();
  pending.resolve({sessions:[summary]});
  await search;
  assert.deepEqual(session.sessions.value,[]);
  assert.equal(manager.searchQuery.value,'');
});

test('late fact save cannot overwrite a different case or restore the old case draft',async()=>{
  const session=await sessionState();
  const pending=deferred();
  const manager=createCaseManager(session,{updateSessionFacts:()=>pending.promise,getSessionFacts:async id=>({...facts,session_id:id})});
  manager.facts.value=facts;manager.factsSessionId.value=sid;
  const save=manager.saveFactUpdates({withheld_amount:300}).catch(()=>null);
  session.sessionId.value=otherSid;
  session.draft.value='NEW CASE DRAFT';
  session.attachments.value=[{id:'new-case-material',status:'confirmed'}];
  session.turns.value=[];
  await nextTick();
  pending.resolve({session:summary,turns:[{turn_id:response.turn_id,user_message:'PRIVATE OLD CASE',response,created_at:summary.created_at}]});
  await save;
  assert.equal(session.sessionId.value,otherSid);
  assert.equal(session.draft.value,'NEW CASE DRAFT');
  assert.equal(session.attachments.value[0].id,'new-case-material');
  assert.deepEqual(session.turns.value,[]);
});

test('same-case fact saving cannot replace newer unsent typing with an old draft snapshot',async()=>{
  const session=await sessionState();
  const pending=deferred();
  const manager=createCaseManager(session,{updateSessionFacts:()=>pending.promise,getSessionFacts:async()=>facts});
  manager.facts.value=facts;manager.factsSessionId.value=sid;
  const save=manager.saveFactUpdates({withheld_amount:300});
  session.draft.value='NEWER UNSENT TEXT';
  session.attachments.value=[{id:'newer-material',status:'confirmed'}];
  pending.resolve({session:summary,turns:[]});
  await save;
  assert.equal(session.draft.value,'NEWER UNSENT TEXT');
  assert.equal(session.attachments.value[0].id,'newer-material');
});

test('a successful fact POST remains successful if the subsequent facts GET fails',async()=>{
  const session=await sessionState();
  const result={session:summary,turns:[{turn_id:response.turn_id,user_message:'LOCAL CONFIRMATION',response,created_at:summary.created_at}]};
  const manager=createCaseManager(session,{updateSessionFacts:async()=>result,getSessionFacts:async()=>{throw new Error('GET temporarily unavailable');}});
  manager.facts.value=facts;manager.factsSessionId.value=sid;
  const saved=await manager.saveFactUpdates({withheld_amount:300});
  assert.equal(saved.session.session_id,sid);
  assert.equal(session.turns.value.length,1);
  assert.equal(session.draft.value,'PRIVATE OLD CASE DRAFT');
});

test('case search distinguishes two accounts with the same account identity mode',async()=>{
  const session=await sessionState();
  session.identity.value='account';session.account.value={user:{id:'owner-a'}};
  const pending=deferred();
  const manager=createCaseManager(session,{listSessions:()=>pending.promise});
  const search=manager.search('private');
  session.account.value={user:{id:'owner-b'}};session.sessions.value=[];
  await nextTick();
  pending.resolve({sessions:[summary]});
  await search;
  assert.deepEqual(session.sessions.value,[]);
});

test('non-finite fact numbers are rejected before JSON can silently turn them into retractions',async()=>{
  const http=await server.ssrLoadModule('/src/api/http.js');
  const originalFetch=globalThis.fetch;
  let called=false;
  globalThis.fetch=async()=>{called=true;throw new Error('should not send');};
  try {
    for (const value of [NaN,Infinity,-Infinity]) {
      await assert.rejects(http.updateSessionFacts(sid,{
        expected_latest_turn_id:response.turn_id,
        expected_scenario_id:'deposit_deduction',updates:{withheld_amount:value},
      }));
    }
    assert.equal(called,false);
  } finally {globalThis.fetch=originalFetch;}
});
