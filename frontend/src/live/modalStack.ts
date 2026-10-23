type Layer = { inert: boolean };
export function createModalStack(lock: () => void, unlock: () => void) {
  const layers: Array<{ node: Layer; original: boolean }> = [];
  function sync() { layers.forEach((entry, index) => { entry.node.inert = index !== layers.length - 1; }); }
  function add(node: Layer) {
    if (!layers.length) lock();
    const entry = { node, original: node.inert }; layers.push(entry); sync();
    return () => {
      const index = layers.indexOf(entry); if (index < 0) return;
      layers.splice(index, 1); entry.node.inert = entry.original;
      if (layers.length) sync(); else unlock();
    };
  }
  return { add };
}
let root: HTMLElement | null = null; let original = false;
export const modalStack = createModalStack(() => {
  root = document.getElementById('root'); original = root?.inert ?? false;
  if (root) root.inert = true;
  document.body.classList.add('live-modal-open');
}, () => {
  if (root) root.inert = original;
  document.body.classList.remove('live-modal-open'); root = null;
});
