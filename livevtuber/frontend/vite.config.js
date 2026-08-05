import { cpSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig } from 'vite';

function copyRuntimeLibraries() {
    return {
        name: 'copy-runtime-libraries',
        closeBundle() {
            const source = resolve(import.meta.dirname, 'lib');
            const target = resolve(import.meta.dirname, 'dist', 'lib');
            mkdirSync(target, { recursive: true });
            cpSync(source, target, { recursive: true, force: true });
        },
    };
}

export default defineConfig({
    root: './',
    plugins: [copyRuntimeLibraries()],
    server: {
        host: '127.0.0.1',
        port: 3000,
        strictPort: true,
        open: '/studio.html',
    },
    build: {
        outDir: 'dist',
        rollupOptions: {
            input: {
                index: resolve(import.meta.dirname, 'index.html'),
                stage: resolve(import.meta.dirname, 'stage.html'),
                studio: resolve(import.meta.dirname, 'studio.html'),
            },
        },
    },
});
