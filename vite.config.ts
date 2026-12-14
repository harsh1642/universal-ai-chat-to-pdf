import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
const processEnv=(globalThis as unknown as {process?:{env?:Record<string,string|undefined>}}).process?.env;
export default defineConfig({ base:processEnv?.VITE_BASE_PATH||'/', plugins:[react()], server:{port:5173} });
