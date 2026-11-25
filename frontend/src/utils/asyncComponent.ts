import { defineAsyncComponent, type AsyncComponentLoader, type Component } from 'vue';
import AsyncPanelLoading from '@/components/common/AsyncPanelLoading.vue';
import AsyncPanelError from '@/components/common/AsyncPanelError.vue';

export interface AsyncPanelOptions {
  delay?: number;
  timeout?: number;
  maxRetries?: number;
}

/**
 * Shared async component wrapper with unified loading & error boundaries
 * and single automatic retry on transient chunk load failure.
 */
export function defineAsyncPanel<T extends Component = Component>(
  loader: AsyncComponentLoader<T>,
  options: AsyncPanelOptions = {}
) {
  const maxRetries = options.maxRetries ?? 1;
  return defineAsyncComponent({
    loader,
    loadingComponent: AsyncPanelLoading,
    errorComponent: AsyncPanelError,
    delay: options.delay ?? 150,
    timeout: options.timeout ?? 20_000,
    onError(_error, retry, fail, attempts) {
      if (attempts <= maxRetries) {
        retry();
      } else {
        fail();
      }
    },
  });
}
