import { ref } from "vue";

export interface ToastItem {
  id: number;
  message: string;
  type?: "info" | "success" | "warning" | "error";
  duration?: number;
}

const toasts = ref<ToastItem[]>([]);
let nextId = 1;

export function useToast() {
  const showToast = (message: string, type: ToastItem["type"] = "info", duration = 3000) => {
    const id = nextId++;
    const item: ToastItem = { id, message, type, duration };
    toasts.value.push(item);
    if (duration > 0) {
      setTimeout(() => {
        dismissToast(id);
      }, duration);
    }
  };

  const dismissToast = (id: number) => {
    toasts.value = toasts.value.filter((t) => t.id !== id);
  };

  return {
    toasts,
    showToast,
    dismissToast,
  };
}
