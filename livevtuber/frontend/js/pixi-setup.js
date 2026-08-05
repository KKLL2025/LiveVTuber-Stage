/**
 * pixi-setup.js — PIXI + Cubism 4 初始化
 * 必须在 pixi-live2d-display 之前 import
 */
import * as PIXI from 'pixi.js';
import '@pixi/unsafe-eval';

window.PIXI = PIXI;

async function loadCubismCore() {
    if (window.Live2DCubismCore) return;

    const coreUrl = new URL('./lib/live2dcubismcore.min.js', document.baseURI).href;
    await new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = coreUrl;
        script.onload = resolve;
        script.onerror = () => reject(new Error(
            '缺少 Live2D Cubism Core。请按 frontend/lib/README.md 从 Live2D 官方 SDK 获取。'
        ));
        document.head.appendChild(script);
    });

    if (!window.Live2DCubismCore) {
        throw new Error('Live2D Cubism Core 文件已加载，但未注册预期的全局对象。');
    }
}

let Live2DModel = null;
let live2dSetupError = null;

try {
    await loadCubismCore();
    // 只注册 Cubism 4；不加载已停止官方下载的 Cubism 2 Core。
    ({ Live2DModel } = await import('pixi-live2d-display/cubism4'));
} catch (error) {
    live2dSetupError = error instanceof Error ? error : new Error(String(error));
}

export { PIXI, Live2DModel, live2dSetupError };
