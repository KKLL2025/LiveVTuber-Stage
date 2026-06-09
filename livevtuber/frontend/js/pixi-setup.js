/**
 * pixi-setup.js — PIXI + Cubism 4 初始化
 * 必须在 pixi-live2d-display 之前 import
 */
import * as PIXI from 'pixi.js';

window.PIXI = PIXI;

// 只注册 Cubism 4（我们的 .moc3 模型用这个）
// 跳过 Cubism 2，避免报错 "Could not find Cubism 2 runtime"
import { Live2DModel, Live2DModel as _unused } from 'pixi-live2d-display/cubism4';

export { PIXI, Live2DModel };