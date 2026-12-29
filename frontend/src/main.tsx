import React from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import { AppErrorBoundary } from './components/FriendlyAnimojiState';
import './styles/editorial-sheet.css';

if (typeof window !== 'undefined') {
  window.addEventListener('unhandledrejection', (event: PromiseRejectionEvent) => {
    const reason: unknown = event.reason;
    const name =
      reason && typeof reason === 'object' && 'name' in reason
        ? String((reason as { name?: unknown }).name ?? '')
        : '';
    const message =
      reason && typeof reason === 'object' && 'message' in reason
        ? String((reason as { message?: unknown }).message ?? '')
        : String(reason ?? '');
    if (
      name === 'AbortError' ||
      /signal is aborted|aborted a request|user aborted/i.test(message)
    ) {
      event.preventDefault();
    }
  });
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </React.StrictMode>,
);
