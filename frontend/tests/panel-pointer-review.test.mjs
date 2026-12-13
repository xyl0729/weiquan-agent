import assert from 'node:assert/strict';
import {before,after,test} from 'node:test';
import {createServer} from 'vite';

let server,usePanelWidths;
before(async()=>{
  server=await createServer({server:{middlewareMode:true,hmr:false,ws:false},appType:'custom'});
  ({usePanelWidths}=await server.ssrLoadModule('/src/composables/usePanelWidths.ts'));
});
after(async()=>{await server?.close();});

function begin(panels){
  let released=0;
  const target={setPointerCapture(){},hasPointerCapture(){return true;},releasePointerCapture(){released++;}};
  panels.onPointerDown('left',{button:0,pointerType:'mouse',pointerId:11,clientX:264,currentTarget:target});
  return ()=>released;
}

test('another pointer cannot move or cancel an active panel drag',()=>{
  const panels=usePanelWidths({hasConversation:()=>true});
  const released=begin(panels);
  panels.onPointerMove({pointerId:22,clientX:400});
  assert.equal(panels.preferredLeftWidth.value,264);
  panels.onPointerCancel({pointerId:22});
  assert.equal(panels.isDragging.value,'left');
  assert.equal(released(),0);
  panels.onPointerMove({pointerId:11,clientX:300});
  assert.equal(panels.preferredLeftWidth.value,300);
  panels.onPointerCancel({pointerId:11});
  assert.equal(panels.isDragging.value,null);
  assert.equal(released(),1);
  panels.destroy();
});

test('unmounting during a drag releases capture, clears panel-resizing class, and preserves existing inline body styles',()=>{
  const oldDocument=globalThis.document;
  const style={cursor:'wait',userSelect:'text'};
  const classes=new Set();
  const classList={
    add(c){classes.add(c);},
    remove(c){classes.delete(c);},
    contains(c){return classes.has(c);},
  };
  globalThis.document={body:{style,classList}};
  try {
    const panels=usePanelWidths({hasConversation:()=>true});
    const released=begin(panels);
    assert.equal(classList.contains('panel-resizing'),true);
    assert.deepEqual(style,{cursor:'wait',userSelect:'text'});
    panels.destroy();
    assert.equal(panels.isDragging.value,null);
    assert.equal(released(),1);
    assert.equal(classList.contains('panel-resizing'),false);
    assert.deepEqual(style,{cursor:'wait',userSelect:'text'});
  } finally {
    if(oldDocument===undefined) delete globalThis.document;
    else globalThis.document=oldDocument;
  }
});
