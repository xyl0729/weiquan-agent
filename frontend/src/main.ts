import { createApp } from 'vue';
import './styles/tokens.css';
import './styles/base.css';
import { initThemeEarly } from './live/theme';

initThemeEarly();

// Preview data is only available in development or explicit preview builds; production always loads live.
const previewEnabled = import.meta.env.DEV || import.meta.env.VITE_ENABLE_PREVIEW === '1';
const preview = previewEnabled && new URLSearchParams(window.location.search).get('preview') === '1';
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
