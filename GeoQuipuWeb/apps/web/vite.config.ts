import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vitest/config';

const internalApiBase = process.env.INTERNAL_API_BASE || 'http://127.0.0.1:8000';

export default defineConfig({
	plugins: [tailwindcss(), sveltekit()],
	optimizeDeps: {
		exclude: ['@duckdb/duckdb-wasm', '@perspective-dev/viewer', '@perspective-dev/client']
	},
	server: {
		proxy: {
			'/api': {
				target: internalApiBase,
				changeOrigin: true
			}
		}
	},
	preview: {
		proxy: {
			'/api': {
				target: internalApiBase,
				changeOrigin: true
			}
		}
	},
	test: {
		include: ['src/**/*.{test,spec}.{js,ts}'],
		environment: 'node'
	}
});
