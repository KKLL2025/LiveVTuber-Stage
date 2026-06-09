import { resolve } from 'node:path';
import { defineConfig } from 'vite';

export default defineConfig({
    root: './',
    server: {
        host: '127.0.0.1',
        port: 3000,
        open: '/studio.html',
    },
    build: {
        outDir: 'dist',
        rollupOptions: {
            input: {
                index: resolve(__dirname, 'index.html'),
                stage: resolve(__dirname, 'stage.html'),
                studio: resolve(__dirname, 'studio.html'),
            },
        },
    },
});
