/**
 * live2d_manager.js — Live2D 模型管理器（v2 分层合并重构）
 *
 * 参数系统设计：
 *   每帧不再混用 _setParam/_addParam，而是分层计算后统一写入。
 *
 *   层级（按覆盖优先级从低到高）：
 *     1. emotion  — 表情基态（覆盖式，持续保持）
 *     2. waiting  — WAITING 方向性偏移（叠加式）
 *     3. idle     — 头/身体/眼球/呼吸微动（叠加式）
 *     4. flutter  — 表情微颤，细微波动（叠加式）
 *     5. action   — 动作序列播放（叠加式）
 *     6. blink    — 眨眼（覆盖式，只覆盖 EyeOpen）
 *     7. lipsync  — 口型同步（覆盖式，只覆盖 MouthOpenY）
 *
 *   每帧流程：
 *     a. 各层分别计算自己的参数贡献 → 返回 {paramId: value} 对象
 *     b. 合并：emotion 作为基态，waiting/idle/flutter/action 叠加
 *     c. blink/lipsync 最后覆盖特定参数
 *     d. 一次性 setParameterValueByIndex 写入所有参数
 */
import { PIXI, Live2DModel, live2dSetupError } from './pixi-setup.js';
import { ActionPlayer } from './action_player.js';

export class Live2DManager {
    constructor(canvas, options = {}) {
        this.canvas = canvas;
        this.viewportElement = canvas?.parentElement || canvas;
        this.modelPath = options.modelPath || null;
        this.app = null;
        this.model = null;
        this.resizeObserver = null;
        this.sceneLayout = {
            x: 0.5,
            y: 1.2,
            scale: 1.0,
            bottom: null,
        };

        // === Idle 微动状态 ===
        this.idleTime = 0;
        this.idleAmplitude = 1.0;
        this.idleSpeed = 0.7;
        this.targetIdleAmplitude = 1.0;
        this.targetIdleSpeed = 1.0;

        // === 情感参数过渡 ===
        this.currentEmotionParams = {};   // 过渡完成后的稳定值
        this.targetEmotionParams = {};    // 目标值
        this.emotionStartParams = {};     // 过渡开始时的快照
        this.emotionTransitionTime = 0.5;
        this.emotionTransitionElapsed = 0;
        this.isEmotionTransitioning = false;

        // === 表情微颤 ===
        this.flutterAmplitude = 0.1;
        this.flutterSpeed = 0.7;
        this.targetFlutterAmplitude = 0.1;
        this.targetFlutterSpeed = 0.7;
        this.flutterTime = 0;

        // === 眨眼 ===
        this.blinkTimer = 0;
        this.nextBlinkTime = this._randomBlinkInterval();
        this.blinkPhase = -1;

        // === 动作序列播放器 ===
        this.actionPlayer = new ActionPlayer();

        // === 口型同步 ===
        this._lipSyncGetter = null;

        // === WAITING 方向性偏移 ===
        this.currentWaitingParams = {};
        this.targetWaitingParams = {};
        this._waitingStartParams = {};
        this.waitingTransitionTime = 0.3;
        this.waitingTransitionElapsed = 0;
        this.isWaitingTransitioning = false;

        // === 参数名映射 ===
        this.PARAM_MAP = {
            head_x: 'ParamAngleX', head_y: 'ParamAngleY', head_z: 'ParamAngleZ',
            eye_r_open: 'ParamEyeROpen', eye_l_open: 'ParamEyeLOpen',
            eye_r_smile: 'ParamEyeRSmile', eye_l_smile: 'ParamEyeLSmile',
            eye_ball_x: 'ParamEyeBallX', eye_ball_y: 'ParamEyeBallY',
            brow_r_y: 'ParamBrowRY', brow_l_y: 'ParamBrowLY',
            brow_r_x: 'ParamBrowRX', brow_l_x: 'ParamBrowLX',
            brow_r_angle: 'ParamBrowRAngle', brow_l_angle: 'ParamBrowLAngle',
            brow_r_form: 'ParamBrowRForm', brow_l_form: 'ParamBrowLForm',
            mouth_open: 'ParamMouthOpenY', mouth_form: 'ParamMouthForm',
            mouth_press: 'ParamMouthPress', mouth_pucker: 'ParamMouthPucker',
            mouth_funnel: 'ParamMouthFunnel', mouth_shrug: 'ParamMouthshrug',
            body_x: 'ParamBodyAngleX', body_y: 'ParamBodyAngleY', body_z: 'ParamBodyAngleZ',
            breath: 'ParamBreath', cheek: 'ParamCheek',
        };

        // 微颤作用的参数白名单（嘴部参数已移除，嘴型应该稳定）
        this.FLUTTER_PARAMS = new Set([
            'ParamEyeRSmile', 'ParamEyeLSmile',
            'ParamEyeROpen', 'ParamEyeLOpen',
            'ParamBrowRY', 'ParamBrowLY',
            'ParamBrowRAngle', 'ParamBrowLAngle',
            'ParamCheek',
        ]);

        // 参数 index 缓存
        this._paramIndexCache = {};
    }

    async init() {
        if (live2dSetupError) {
            throw live2dSetupError;
        }
        if (!Live2DModel) {
            throw new Error('Live2D 运行时尚未准备。');
        }

        this.app = new PIXI.Application({
            view: this.canvas,
            resizeTo: this.viewportElement,
            backgroundAlpha: 0,
            antialias: true,
            autoDensity: true,
            resolution: window.devicePixelRatio || 1,
        });

        try {
            const modelPath = await this._resolveModelPath();
            this.model = await Live2DModel.from(
                modelPath,
                { autoHitTest: false, autoFocus: false }
            );
        } catch (e) {
            const detail = e instanceof Error ? e.message : String(e);
            throw new Error(`Live2D 模型加载失败：${detail}`);
        }

        // pixi-live2d-display 兼容修复
        if (this.model && typeof this.model.isInteractive !== 'function') {
            this.model.isInteractive = () => true;
        }
        const patchInteractive = (obj) => {
            if (obj && typeof obj.isInteractive !== 'function') {
                obj.isInteractive = () => true;
            }
            if (obj.children) {
                for (const child of obj.children) patchInteractive(child);
            }
        };
        patchInteractive(this.model);

        this.model.anchor.set(0.5, 0.5);
        this._baseModelWidth = this.model.width;
        this._baseModelHeight = this.model.height;
        this._fitModel();
        this.app.stage.addChild(this.model);
        window.addEventListener('resize', () => this._fitModel());
        if (typeof ResizeObserver !== 'undefined' && this.viewportElement) {
            this.resizeObserver = new ResizeObserver(() => this._fitModel());
            this.resizeObserver.observe(this.viewportElement);
        }

        this.app.ticker.add((delta) => this._onTick(delta));

        console.log('[Live2D] 模型初始化完成');
        console.log('[Live2D] 参数数量:', this.model.internalModel?.coreModel?.getParameterCount?.() || 'unknown');
    }

    async _resolveModelPath() {
        if (this.modelPath) return this.modelPath;
        try {
            const response = await fetch('./model.local.json', { cache: 'no-store' });
            if (response.ok) {
                const localConfig = await response.json();
                if (typeof localConfig.modelPath === 'string' && localConfig.modelPath.trim()) {
                    return localConfig.modelPath.trim();
                }
            }
        } catch {
            // Public clones are allowed to run without a local model config.
        }
        return './live2d-models/local-model/model.model3.json';
    }

    _fitModel() {
        if (!this.model) return;
        const rect = this.viewportElement?.getBoundingClientRect?.();
        const w = rect?.width || this.canvas?.clientWidth || window.innerWidth;
        const h = rect?.height || this.canvas?.clientHeight || window.innerHeight;
        if (!w || !h) return;
        const scale = Math.min(w / this._baseModelWidth, h / this._baseModelHeight) * 2 * this.sceneLayout.scale;
        this.model.scale.set(scale);
        this.model.x = w * this.sceneLayout.x;
        if (Number.isFinite(this.sceneLayout.bottom)) {
            this.model.y = h - this.sceneLayout.bottom - this.model.height / 2;
        } else {
            this.model.y = h * this.sceneLayout.y;
        }
    }

    // ================================================================
    //  主循环：分层计算 → 合并 → 一次写入
    // ================================================================

    _onTick(delta) {
        if (!this.model?.internalModel?.coreModel) return;
        const core = this.model.internalModel.coreModel;
        const dt = delta / 60;

        this.idleTime += dt * this.idleSpeed;
        this.blinkTimer += dt;
        this.flutterTime += dt * this.flutterSpeed;

        // 平滑过渡调制参数
        this.idleAmplitude += (this.targetIdleAmplitude - this.idleAmplitude) * 0.05;
        this.idleSpeed += (this.targetIdleSpeed - this.idleSpeed) * 0.05;
        this.flutterAmplitude += (this.targetFlutterAmplitude - this.flutterAmplitude) * 0.05;
        this.flutterSpeed += (this.targetFlutterSpeed - this.flutterSpeed) * 0.05;

        // 各层独立计算
        const emotionLayer  = this._computeEmotionLayer(dt);
        const waitingLayer  = this._computeWaitingLayer(dt);
        const idleLayer     = this._computeIdleLayer();
        const flutterLayer  = this._computeFlutterLayer();
        const actionLayer   = this._computeActionLayer(dt);
        const blinkLayer    = this._computeBlinkLayer(dt);
        const lipSyncLayer  = this._computeLipSyncLayer();

        // 合并
        const merged = {};

        // emotion 作为基态
        for (const [p, v] of Object.entries(emotionLayer)) {
            merged[p] = v;
        }

        // 叠加层
        for (const layer of [waitingLayer, idleLayer, flutterLayer, actionLayer]) {
            for (const [p, v] of Object.entries(layer)) {
                merged[p] = (merged[p] || 0) + v;
            }
        }

        // 覆盖层（blink, lipsync 覆盖特定参数）
        for (const [p, v] of Object.entries(blinkLayer)) {
            merged[p] = v;
        }
        for (const [p, v] of Object.entries(lipSyncLayer)) {
            merged[p] = v;
        }

        // 一次性写入
        for (const [p, v] of Object.entries(merged)) {
            this._writeParam(core, p, v);
        }
    }

    // ================================================================
    //  各层计算函数
    // ================================================================

    _computeEmotionLayer(dt) {
        const result = {};

        if (this.isEmotionTransitioning) {
            this.emotionTransitionElapsed += dt;
            let t = Math.min(this.emotionTransitionElapsed / this.emotionTransitionTime, 1.0);
            t = t * t * (3 - 2 * t); // ease-in-out

            const allParams = new Set([
                ...Object.keys(this.emotionStartParams),
                ...Object.keys(this.targetEmotionParams)
            ]);

            for (const paramId of allParams) {
                const s = this.emotionStartParams[paramId] || 0;
                const e = this.targetEmotionParams[paramId] || 0;
                result[paramId] = s + (e - s) * t;
            }

            if (this.emotionTransitionElapsed >= this.emotionTransitionTime) {
                for (const paramId of allParams) {
                    const finalVal = this.targetEmotionParams[paramId] || 0;
                    if (Math.abs(finalVal) < 0.001) {
                        delete this.currentEmotionParams[paramId];
                    } else {
                        this.currentEmotionParams[paramId] = finalVal;
                    }
                }
                this.isEmotionTransitioning = false;
                console.log('[Live2D] 情感过渡完成');
            }
        } else {
            // 稳态：持续输出当前值
            for (const [paramId, value] of Object.entries(this.currentEmotionParams)) {
                result[paramId] = value;
            }
        }

        return result;
    }

    _computeWaitingLayer(dt) {
        const result = {};

        if (this.isWaitingTransitioning) {
            this.waitingTransitionElapsed += dt;
            let t = Math.min(this.waitingTransitionElapsed / this.waitingTransitionTime, 1.0);
            t = t * t * (3 - 2 * t);

            const allParams = new Set([
                ...Object.keys(this._waitingStartParams),
                ...Object.keys(this.targetWaitingParams)
            ]);

            for (const paramId of allParams) {
                const s = this._waitingStartParams[paramId] || 0;
                const e = this.targetWaitingParams[paramId] || 0;
                this.currentWaitingParams[paramId] = s + (e - s) * t;
            }

            if (this.waitingTransitionElapsed >= this.waitingTransitionTime) {
                for (const paramId of allParams) {
                    const finalVal = this.targetWaitingParams[paramId] || 0;
                    if (Math.abs(finalVal) < 0.001) {
                        delete this.currentWaitingParams[paramId];
                    } else {
                        this.currentWaitingParams[paramId] = finalVal;
                    }
                }
                this.isWaitingTransitioning = false;
                this._waitingStartParams = {};
            }
        }

        for (const [paramId, value] of Object.entries(this.currentWaitingParams)) {
            result[paramId] = value;
        }
        return result;
    }

    _computeIdleLayer() {
        const amp = this.idleAmplitude;
        const t = this.idleTime;
        return {
            'ParamBreath':     (Math.sin(t * 0.8 * Math.PI * 2) * 0.5 + 0.5) * amp * 0.3,
            'ParamAngleX':     (Math.sin(t * 0.31) * 0.6 + Math.sin(t * 0.73) * 0.3 + Math.sin(t * 1.17) * 0.1) * 0.2 * amp,
            'ParamAngleY':     (Math.sin(t * 0.27 + 1.5) * 0.5 + Math.sin(t * 0.61 + 0.8) * 0.3 + Math.sin(t * 1.03 + 2.1) * 0.2) * 0.1 * amp,
            'ParamAngleZ':     (Math.sin(t * 0.23 + 3.0) * 0.6 + Math.sin(t * 0.53 + 1.2) * 0.4) * 0.1 * amp,
            'ParamBodyAngleX': (Math.sin(t * 0.17) * 0.7 + Math.sin(t * 0.41) * 0.3) * 1.5 * amp,
            'ParamEyeBallX':   (Math.sin(t * 0.43 + 4.0) * 0.5 + Math.sin(t * 0.97 + 2.0) * 0.3) * 0.03 * amp,
            'ParamEyeBallY':   (Math.sin(t * 0.37 + 5.0) * 0.4 + Math.sin(t * 0.83 + 3.0) * 0.3) * 0.01 * amp,
        };
    }

    _computeFlutterLayer() {
        const result = {};
        if (this.flutterAmplitude < 0.01) return result;

        const t = this.flutterTime;
        const amp = this.flutterAmplitude;

        const SYNC_GROUPS = [
            ['ParamEyeRSmile', 'ParamEyeLSmile'],
            ['ParamEyeROpen', 'ParamEyeLOpen'],
            ['ParamBrowRY', 'ParamBrowLY'],
            ['ParamBrowRAngle', 'ParamBrowLAngle'],
        ];
        const seedMap = {};
        let seedCounter = 0;
        for (const group of SYNC_GROUPS) {
            seedCounter += 1;
            for (const paramId of group) seedMap[paramId] = seedCounter;
        }

        for (const paramId of this.FLUTTER_PARAMS) {
            const baseValue = this.currentEmotionParams[paramId] || 0;
            if (Math.abs(baseValue) < 0.01) continue;

            const seed = seedMap[paramId] || (++seedCounter);
            const flutter = (
                Math.sin(t * 0.47 + seed * 2.3) * 0.6 +
                Math.sin(t * 1.13 + seed * 1.7) * 0.3 +
                Math.sin(t * 2.31 + seed * 3.1) * 0.1
            ) * amp * Math.abs(baseValue);

            result[paramId] = flutter;
        }
        return result;
    }

    _computeActionLayer(dt) {
        if (!this.actionPlayer.isActive) return {};
        return this.actionPlayer.update(dt);
    }

    _computeBlinkLayer(dt) {
        const result = {};
        if (this.blinkPhase >= 0) {
            this.blinkPhase += dt * 8;
            let blinkValue;
            if (this.blinkPhase < 0.4) {
                blinkValue = 1.0 - (this.blinkPhase / 0.4);
            } else if (this.blinkPhase < 1.0) {
                blinkValue = (this.blinkPhase - 0.4) / 0.6;
            } else {
                blinkValue = 1.0;
                this.blinkPhase = -1;
                this.nextBlinkTime = this._randomBlinkInterval();
                this.blinkTimer = 0;
            }
            result['ParamEyeROpen'] = blinkValue;
            result['ParamEyeLOpen'] = blinkValue;
        } else if (this.blinkTimer >= this.nextBlinkTime) {
            this.blinkPhase = 0;
        }
        return result;
    }

    _computeLipSyncLayer() {
        if (!this._lipSyncGetter) return {};
        const mouthOpen = this._lipSyncGetter();
        if (mouthOpen > 0.01) {
            return { 'ParamMouthOpenY': mouthOpen };
        }
        return {};
    }

    // ================================================================
    //  参数写入
    // ================================================================

    _writeParam(core, paramId, value) {
        let index = this._paramIndexCache[paramId];
        if (index === undefined) {
            try { index = core.getParameterIndex(paramId); }
            catch (e) { index = -1; }
            this._paramIndexCache[paramId] = index;
        }
        if (index >= 0) {
            core.setParameterValueByIndex(index, value);
        }
    }

    _randomBlinkInterval() {
        return 2.5 + Math.random() * 4;
    }

    // ================================================================
    //  外部接口
    // ================================================================

    setEmotionParams(params, transitionTime = 0.5) {
        const newTarget = {};
        for (const [key, value] of Object.entries(params)) {
            const paramId = this.PARAM_MAP[key] || key;
            newTarget[paramId] = value;
        }

        // 旧参数中有、新目标中没有的，过渡回 0
        for (const paramId of Object.keys(this.currentEmotionParams)) {
            if (!(paramId in newTarget)) {
                newTarget[paramId] = 0;
            }
        }

        // ★ 记录过渡起始值 = 当前实际表情值
        this.emotionStartParams = { ...this.currentEmotionParams };
        for (const paramId of Object.keys(newTarget)) {
            if (!(paramId in this.emotionStartParams)) {
                this.emotionStartParams[paramId] = 0;
            }
        }

        this.targetEmotionParams = newTarget;
        this.emotionTransitionTime = transitionTime;
        this.emotionTransitionElapsed = 0;
        this.isEmotionTransitioning = true;

        console.log('[Live2D] 情感过渡开始:', Object.keys(newTarget).length, '个参数,', transitionTime, '秒');
    }

    setFlutter(flutter) {
        if (flutter.amplitude !== undefined) this.targetFlutterAmplitude = flutter.amplitude;
        if (flutter.speed !== undefined) this.targetFlutterSpeed = flutter.speed;
    }

    setWaitingOverride(params, transitionTime = 0.3) {
        const newTarget = {};
        for (const [key, value] of Object.entries(params)) {
            const paramId = this.PARAM_MAP[key] || key;
            newTarget[paramId] = value;
        }
        for (const paramId of Object.keys(this.currentWaitingParams)) {
            if (!(paramId in newTarget)) newTarget[paramId] = 0;
        }

        this._waitingStartParams = { ...this.currentWaitingParams };
        for (const paramId of Object.keys(newTarget)) {
            if (!(paramId in this._waitingStartParams)) this._waitingStartParams[paramId] = 0;
        }

        this.targetWaitingParams = newTarget;
        this.waitingTransitionTime = transitionTime;
        this.waitingTransitionElapsed = 0;
        this.isWaitingTransitioning = true;
        console.log('[Live2D] WAITING 偏移开始:', Object.keys(newTarget).length, '个参数');
    }

    clearWaitingOverride(transitionTime = 0.3) {
        const newTarget = {};
        for (const paramId of Object.keys(this.currentWaitingParams)) {
            newTarget[paramId] = 0;
        }
        if (Object.keys(newTarget).length === 0) return;

        this._waitingStartParams = { ...this.currentWaitingParams };
        this.targetWaitingParams = newTarget;
        this.waitingTransitionTime = transitionTime;
        this.waitingTransitionElapsed = 0;
        this.isWaitingTransitioning = true;
    }

    setIdleModulation(modulation) {
        if (modulation.idle_amplitude !== undefined) this.targetIdleAmplitude = modulation.idle_amplitude;
        if (modulation.idle_speed !== undefined) this.targetIdleSpeed = modulation.idle_speed;
    }

    setLipSyncSource(getter) {
        this._lipSyncGetter = getter;
    }

    setSceneLayout(layout = {}) {
        this.sceneLayout = {
            ...this.sceneLayout,
            ...layout,
        };
        if (this.model) {
            this._fitModel();
        }
    }

    playAction(actionName) {
        return this.actionPlayer.play(actionName);
    }

    stopAction() {
        this.actionPlayer.stop();
    }

    // ========== 美术预设表情 ==========

    triggerExpression(expressionName, fadeTime = 0.3) {
        if (!this.model) return;
        try {
            const index = this._findExpressionIndex(expressionName);
            if (index >= 0) {
                this.model.expression(index);
                console.log(`[Live2D] 触发表情: ${expressionName} (索引: ${index})`);
            } else {
                console.warn(`[Live2D] 未找到表情: ${expressionName}`);
            }
        } catch (e) {
            console.error('[Live2D] 表情触发失败:', e);
        }
    }

    clearExpression(fadeTime = 0.5) {
        if (!this.model) return;
        try {
            const defaultIndex = this._findExpressionIndex('一键默认');
            if (defaultIndex >= 0) this.model.expression(defaultIndex);
        } catch (e) {
            console.error('[Live2D] 清除表情失败:', e);
        }
    }

    _findExpressionIndex(name) {
        if (!this.model?.internalModel?.settings?.expressions) return -1;
        const expressions = this.model.internalModel.settings.expressions;
        for (let i = 0; i < expressions.length; i++) {
            const expName = expressions[i].Name || expressions[i].File || '';
            if (expName.includes(name)) return i;
        }
        return -1;
    }
}
