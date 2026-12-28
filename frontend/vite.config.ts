import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function loadInfraFirebaseFallback(): Record<string, string> {
  const manifestPath = path.resolve(__dirname, '../infra/infra_manifest.json');
  try {
    if (!fs.existsSync(manifestPath)) {
      return {};
    }
    const raw = JSON.parse(fs.readFileSync(manifestPath, 'utf-8')) as Record<string, unknown>;
    const firebaseBlock = raw.firebase as Record<string, unknown> | undefined;
    const nestedWebConfig = firebaseBlock?.webConfig as Record<string, unknown> | undefined;
    const candidate =
      (raw.firebase_web_config as Record<string, unknown> | undefined) ??
      (raw.firebaseConfig as Record<string, unknown> | undefined) ??
      nestedWebConfig ??
      firebaseBlock ??
      raw;

    const pick = (keys: string[]): string => {
      for (const key of keys) {
        const val = candidate?.[key] ?? nestedWebConfig?.[key] ?? raw?.[key];
        if (typeof val === 'string' && val.trim().length > 0) {
          return val.trim();
        }
      }
      return '';
    };

    return {
      apiKey: pick(['apiKey', 'api_key']),
      authDomain: pick(['authDomain', 'auth_domain']),
      projectId: pick(['projectId', 'project_id', 'gcp_project_id']) || 'gemini-sprints26hyd-1328',
      storageBucket: pick(['storageBucket', 'storage_bucket']),
      messagingSenderId: pick(['messagingSenderId', 'messaging_sender_id']),
      appId: pick(['appId', 'app_id']),
    };
  } catch {
    return {};
  }
}

export default defineConfig({
  plugins: [react()],
  define: {
    __INFRA_FIREBASE_CONFIG__: JSON.stringify(loadInfraFirebaseFallback()),
  },
  server: {
    port: 5173,
    fs: {
      allow: ['..'],
    },
    proxy: {
      '/api': {
        target: 'http://localhost:8080',
        changeOrigin: true,
        ws: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 900,
  },
});
