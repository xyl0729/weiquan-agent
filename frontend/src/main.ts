import { createApp } from 'vue';
import './styles/tokens.css';
import './styles/base.css';

// Preview data is an explicit, lazy-loaded branch; the default application is live.
const preview = new URLSearchParams(window.location.search).get('preview') === '1';
const application = preview ? import('./preview/PreviewApp.vue') : import('./live/App.vue');
void application.then(({ default: App }) => createApp(App).mount('#root')).catch(() => {
  const root = document.getElementById('root');
  if (root) {
    const message = document.createElement('p');
    message.textContent = '界面加载未完成，请刷新页面重试。';
    message.setAttribute('role', 'alert');
    root.replaceChildren(message);
  }
});
