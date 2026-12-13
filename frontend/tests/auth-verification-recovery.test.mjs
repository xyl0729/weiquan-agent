import assert from 'node:assert/strict';
import { before,after,test } from 'node:test';
import { createServer } from 'vite';
let server,createAuthFlow;
before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  ({createAuthFlow}=await server.ssrLoadModule('/src/live/auth.ts'));
});
after(async()=>{await server?.close();});

test('consumed successful email verification survives account refresh failure',async()=>{
  let verified=0;
  const flow=createAuthFlow({newCase(){},initialize:async()=>{throw new Error('synthetic offline');}},
    {verifyEmail:async()=>{verified++;}});
  flow.setMode('verify');flow.email.value='synthetic@example.com';flow.code.value='123456';
  await flow.submit();
  assert.equal(verified,1);assert.equal(flow.mode.value,'login');assert.equal(flow.code.value,'');
  assert.match(flow.notice.value,/验证成功/);
  assert.equal(flow.pending.value,false);
  assert.equal(flow.error.value,'');
});

test('failed verification does not claim success or consume the local code',async()=>{
  let initialized=0;
  const flow=createAuthFlow({initialize:async()=>{initialized++;}},
    {verifyEmail:async()=>{throw new Error('验证码不可用');}});
  flow.setMode('verify');flow.email.value='synthetic@example.com';flow.code.value='123456';
  await flow.submit();
  assert.equal(flow.mode.value,'verify');assert.equal(flow.code.value,'123456');
  assert.equal(initialized,0);assert.equal(flow.notice.value,'');assert.ok(flow.error.value);
});
