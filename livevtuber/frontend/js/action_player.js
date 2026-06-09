/**
 * action_player.js — 动作序列播放器
 * 
 * 在前端 ticker 循环中运行，按关键帧插值生成参数偏移量。
 * 与 idle 微动和表情参数叠加（additive 模式）。
 * 
 * 使用方法：
 *   const player = new ActionPlayer();
 *   player.play("nod");           // 播放点头
 *   const offsets = player.update(dt);  // 每帧调用，返回参数偏移
 *   player.stop();                // 停止当前动作
 */

import { ACTION_LIBRARY } from './action_library.js';

export class ActionPlayer {
    constructor() {
        this.currentAction = null;   // 当前动作定义
        this.actionName = null;      // 当前动作名称
        this.elapsed = 0;            // 已播放时间
        this.isPlaying = false;
        this.onComplete = null;      // 播放完成回调

        // 衰减状态：动作结束后平滑回零
        this.isDecaying = false;
        this.decayTime = 0.3;        // 衰减时长（秒）
        this.decayElapsed = 0;
        this.decayStartOffsets = {};  // 衰减起始偏移量

        // 参数名 → Live2D 参数ID 映射
        this.PARAM_MAP = {
            head_x: 'ParamAngleX', head_y: 'ParamAngleY', head_z: 'ParamAngleZ',
            eye_r_open: 'ParamEyeROpen', eye_l_open: 'ParamEyeLOpen',
            eye_r_smile: 'ParamEyeRSmile', eye_l_smile: 'ParamEyeLSmile',
            eye_ball_x: 'ParamEyeBallX', eye_ball_y: 'ParamEyeBallY',
            brow_r_y: 'ParamBrowRY', brow_l_y: 'ParamBrowLY',
            brow_r_angle: 'ParamBrowRAngle', brow_l_angle: 'ParamBrowLAngle',
            mouth_open: 'ParamMouthOpenY', mouth_form: 'ParamMouthForm',
            mouth_press: 'ParamMouthPress', mouth_pucker: 'ParamMouthPucker',
            mouth_funnel: 'ParamMouthFunnel', mouth_shrug: 'ParamMouthshrug',
            body_x: 'ParamBodyAngleX', body_y: 'ParamBodyAngleY', body_z: 'ParamBodyAngleZ',
            cheek: 'ParamCheek',
        };
    }

    /**
     * 播放指定动作
     * @param {string} actionName - 动作名称（如 "nod", "shake_head"）
     * @returns {boolean} 是否成功开始播放
     */
    play(actionName) {
        const action = ACTION_LIBRARY[actionName];
        if (!action) {
            console.warn(`[ActionPlayer] 未知动作: ${actionName}`);
            return false;
        }

        // 优先级检查：低优先级不能打断高优先级
        if (this.isPlaying && this.currentAction) {
            if (action.priority < this.currentAction.priority) {
                console.log(`[ActionPlayer] ${actionName}(优先级${action.priority}) 被 ${this.actionName}(优先级${this.currentAction.priority}) 阻挡`);
                return false;
            }
        }

        // 如果正在衰减，直接切换
        this.isDecaying = false;

        this.currentAction = action;
        this.actionName = actionName;
        this.elapsed = 0;
        this.isPlaying = true;

        console.log(`[ActionPlayer] 播放: ${actionName} (${action.duration > 0 ? action.duration + 's' : '持续'})`);
        return true;
    }

    /**
     * 停止当前动作（进入衰减阶段）
     */
    stop() {
        if (!this.isPlaying && !this.isDecaying) return;

        if (this.isPlaying) {
            // 获取当前偏移量作为衰减起点
            this.decayStartOffsets = this._getCurrentOffsets();
            this.isPlaying = false;
            this.isDecaying = true;
            this.decayElapsed = 0;
            console.log(`[ActionPlayer] 停止: ${this.actionName}, 开始衰减`);
        }

        this.currentAction = null;
        this.actionName = null;
    }

    /**
     * 每帧更新，返回当前的参数偏移量
     * @param {number} dt - 帧间隔（秒）
     * @returns {Object} Live2D参数ID → 偏移值 的字典，无偏移时返回空对象
     */
    update(dt) {
        // 衰减阶段：平滑回零
        if (this.isDecaying) {
            return this._updateDecay(dt);
        }

        if (!this.isPlaying || !this.currentAction) {
            return {};
        }

        this.elapsed += dt;
        const action = this.currentAction;

        // 检查是否播放结束
        if (action.duration > 0 && this.elapsed >= action.duration) {
            // 动作播完，进入衰减
            const finalOffsets = this._interpolateKeyframes(action.keyframes, action.duration);
            this.decayStartOffsets = this._mapToLive2DParams(finalOffsets);
            this.isPlaying = false;
            this.currentAction = null;

            // 如果最后一帧全是零，跳过衰减
            const hasNonZero = Object.values(this.decayStartOffsets).some(v => Math.abs(v) > 0.01);
            if (hasNonZero) {
                this.isDecaying = true;
                this.decayElapsed = 0;
            } else {
                this.actionName = null;
            }

            if (this.onComplete) {
                this.onComplete(this.actionName);
            }

            return this.isDecaying ? this.decayStartOffsets : {};
        }

        // 插值当前帧
        const rawOffsets = this._interpolateKeyframes(action.keyframes, this.elapsed);
        return this._mapToLive2DParams(rawOffsets);
    }

    /**
     * 衰减更新：从 decayStartOffsets 平滑过渡到全零
     */
    _updateDecay(dt) {
        this.decayElapsed += dt;
        let t = Math.min(this.decayElapsed / this.decayTime, 1.0);
        // Ease-out
        t = 1 - (1 - t) * (1 - t);

        const result = {};
        for (const [paramId, startValue] of Object.entries(this.decayStartOffsets)) {
            const decayed = startValue * (1 - t);
            if (Math.abs(decayed) > 0.001) {
                result[paramId] = decayed;
            }
        }

        if (this.decayElapsed >= this.decayTime) {
            this.isDecaying = false;
            this.decayStartOffsets = {};
            this.actionName = null;
            return {};
        }

        return result;
    }

    /**
     * 关键帧插值
     */
    _interpolateKeyframes(keyframes, time) {
        if (keyframes.length === 0) return {};

        // 找到 time 所在的两个关键帧
        let prev = keyframes[0];
        let next = keyframes[keyframes.length - 1];

        for (let i = 0; i < keyframes.length - 1; i++) {
            if (time >= keyframes[i].t && time <= keyframes[i + 1].t) {
                prev = keyframes[i];
                next = keyframes[i + 1];
                break;
            }
        }

        // 如果还没到第一帧
        if (time <= prev.t) return this._extractParams(prev);
        // 如果超过最后一帧
        if (time >= next.t && next === keyframes[keyframes.length - 1]) {
            return this._extractParams(next);
        }

        // 线性插值（两帧之间）
        const segDuration = next.t - prev.t;
        let localT = segDuration > 0 ? (time - prev.t) / segDuration : 0;
        // Smooth step 让动作更自然
        localT = localT * localT * (3 - 2 * localT);

        const result = {};
        // 收集两帧中所有出现过的参数名
        const allKeys = new Set([
            ...Object.keys(prev).filter(k => k !== 't'),
            ...Object.keys(next).filter(k => k !== 't'),
        ]);

        for (const key of allKeys) {
            const v0 = prev[key] ?? 0;
            const v1 = next[key] ?? 0;
            result[key] = v0 + (v1 - v0) * localT;
        }

        return result;
    }

    /**
     * 从关键帧对象中提取参数（排除 t）
     */
    _extractParams(keyframe) {
        const result = {};
        for (const [key, value] of Object.entries(keyframe)) {
            if (key !== 't') result[key] = value;
        }
        return result;
    }

    /**
     * 抽象参数名 → Live2D 参数ID
     */
    _mapToLive2DParams(rawOffsets) {
        const result = {};
        for (const [key, value] of Object.entries(rawOffsets)) {
            const paramId = this.PARAM_MAP[key] || key;
            result[paramId] = value;
        }
        return result;
    }

    /**
     * 获取当前播放位置的偏移量（用于衰减起点）
     */
    _getCurrentOffsets() {
        if (!this.currentAction) return {};
        const rawOffsets = this._interpolateKeyframes(this.currentAction.keyframes, this.elapsed);
        return this._mapToLive2DParams(rawOffsets);
    }

    /**
     * 是否正在播放或衰减
     */
    get isActive() {
        return this.isPlaying || this.isDecaying;
    }
}
