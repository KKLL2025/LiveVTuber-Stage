/**
 * action_library.js — 动作关键帧库
 * 
 * 每个动作定义：
 *   duration: 总时长（秒）
 *   keyframes: 关键帧数组，每帧 { t: 时间点(秒), 参数名: 值 }
 *   priority: 优先级（高优先级打断低优先级，同级忽略）
 *   blend: "additive"（叠加到当前表情上）或 "override"（覆盖对应参数）
 * 
 * 参数名用抽象名（head_y, head_x 等），player 内部映射为 Live2D 参数ID
 * 
 * 调参说明：
 *   - head_x/y/z 范围 -30~30（角度）
 *   - body_x/y/z 范围 -10~10
 *   - 表情参数范围 -1~1 或 0~1
 *   - t 值必须递增，第一帧 t=0，最后一帧 t=duration
 *   - 动作播完后自动平滑回 0（由 player 处理）
 */

export const ACTION_LIBRARY = {

    // ===== 头部动作 =====

    nod: {
        duration: 1.35,
        priority: 2,
        blend: "additive",
        keyframes: [
            { t: 0.0,  head_y: 0, body_y: 0, head_z: 0, body_x: 0 },
            { t: 0.14, head_y: 4, body_y: 1.4, head_z: 1.5, body_x: 0.6 },
            { t: 0.4,  head_y: -20, body_y: -3.8, head_z: -2.5, body_x: -0.9 },
            { t: 0.68, head_y: 8.5, body_y: 4.8, head_z: 2.0, body_x: 0.7 },
            { t: 0.96, head_y: -8.5, body_y: -1.4, head_z: -0.9, body_x: -0.3 },
            { t: 1.16, head_y: 1.8, body_y: 0.7, head_z: 0.35, body_x: 0.12 },
            { t: 1.35, head_y: 0, body_y: 0, head_z: 0, body_x: 0 },
        ],
    },

    shake_head: {
        duration: 1.2,
        priority: 2,
        blend: "additive",
        keyframes: [
            { t: 0.0,  head_x: 0, body_x: 0, head_z: 0 },
            { t: 0.12, head_x: 3, body_x: 0.6, head_z: 1.0 },
            { t: 0.34, head_x: -14, body_x: -2.0, head_z: -3.0 },
            { t: 0.58, head_x: 13, body_x: 1.8, head_z: 2.5 },
            { t: 0.82, head_x: -9, body_x: -1.0, head_z: -1.5 },
            { t: 1.02, head_x: 4, body_x: 0.4, head_z: 0.8 },
            { t: 1.2,  head_x: 0, body_x: 0, head_z: 0 },
        ],
    },

    tilt_head: {
        duration: 1.5,
        priority: 1,
        blend: "additive",
        keyframes: [
            { t: 0.0, head_z: 0,  body_x: 0,   body_y: 0 },
            { t: 0.7, head_z: 16, body_x: 1.2, body_y: 0.8 },
            { t: 1.2, head_z: 5,  body_x: 0.5, body_y: 0.2 },
            { t: 1.5, head_z: 0,  body_x: 0,   body_y: 0 },
        ],
    },

    // ===== 身体动作 =====

    lean_forward: {
        duration: 2.0,
        priority: 2,
        blend: "additive",
        keyframes: [
            { t: 0.0, body_y: 0,  head_y: 0,  head_z: 0 },
            { t: 0.2, body_y: -1.5, head_y: 1.0, head_z: -1.0 },
            { t: 0.78, body_y: 18, head_y: -4.0, head_z: 2.0 },
            { t: 1.18, body_y: 22, head_y: -5.5, head_z: 2.5 },
            { t: 1.52, body_y: 11, head_y: -2.0, head_z: 1.0 },
            { t: 1.78, body_y: 4,  head_y: -0.6, head_z: 0.2 },
            { t: 2.0, body_y: 0,  head_y: 0,  head_z: 0 }, 
        ],
    },

    lean_back: {
        duration: 1.25,
        priority: 1,
        blend: "additive",
        keyframes: [
            { t: 0.0,  body_y: 0,   head_y: 0,   head_z: 0 },
            { t: 0.14, body_y: 1.0, head_y: -0.8, head_z: 0.6 },
            { t: 0.48, body_y: -4.5, head_y: 3.5, head_z: -1.6 },
            { t: 0.78, body_y: -6.2, head_y: 4.6, head_z: -2.0 },
            { t: 1.0,  body_y: -2.8, head_y: 1.8, head_z: -0.7 },
            { t: 1.25, body_y: 0,   head_y: 0,   head_z: 0 },
        ],
    },

    // ===== 表情动作（短暂的表情变化）=====

    blink_surprised: {
        duration: 0.88,
        priority: 3,
        blend: "additive",
        keyframes: [
            { t: 0.0,  head_y: 0,   body_y: 0,   eye_r_open: 0,   eye_l_open: 0,   brow_r_y: 0,   brow_l_y: 0,   mouth_open: 0,    mouth_form: 0 },
            { t: 0.16, head_y: 2.5, body_y: 2.0, eye_r_open: 0.08, eye_l_open: 0.08, brow_r_y: 0.12, brow_l_y: 0.12, mouth_open: 0.02, mouth_form: 0.04 },
            { t: 0.36, head_y: -5.5, body_y: -6.0, eye_r_open: 0.42, eye_l_open: 0.42, brow_r_y: 0.82, brow_l_y: 0.82, mouth_open: 0.22, mouth_form: 0.16 },
            { t: 0.58, head_y: 1.8, body_y: 1.4, eye_r_open: 0.2,  eye_l_open: 0.2,  brow_r_y: 0.38, brow_l_y: 0.38, mouth_open: 0.08, mouth_form: 0.06 },
            { t: 0.88, head_y: 0,   body_y: 0,   eye_r_open: 0,   eye_l_open: 0,   brow_r_y: 0,   brow_l_y: 0,   mouth_open: 0,    mouth_form: 0 },
        ],
    },

    sigh: {
        duration: 2,
        priority: 1,
        blend: "additive",
        keyframes: [
            { t: 0.0, head_y: 0, head_x: 0, eye_r_open: 0, eye_l_open: 0, mouth_open: 0, body_y: 0 },
            { t: 0.3, head_y: -4, head_x: 5, eye_r_open: -0.2, eye_l_open: -0.2, mouth_open: 0.25, body_y: -1.0 },
            { t: 1, head_y: -6, head_x: -5, eye_r_open: -0.3, eye_l_open: -0.3, mouth_open: 0.5, body_y: -2.2 },
            { t: 1.5, head_y: -4, head_x: 5, eye_r_open: -0.15, eye_l_open: -0.15, mouth_open: 0.1, body_y: -0.9 },
            { t: 2, head_y: 0, head_x: 0, eye_r_open: 0, eye_l_open: 0, mouth_open: 0, body_y: 0 },
        ],
    },

    pout: {
        duration: 1.7,
        priority: 2,
        blend: "additive",
        keyframes: [
            { t: 0.0, mouth_pucker: 0,    mouth_form: 0,    cheek: 0,   head_z: 0,    body_x: 0,    body_y: 0 },
            { t: 0.3, mouth_pucker: 0.45, mouth_form: -0.24, cheek: 0.22, head_z: -2.2, body_x: -0.25, body_y: 0.1 },
            { t: 0.78, mouth_pucker: 1.38, mouth_form: -0.7, cheek: 1.18, head_z: -8.5, body_x: -0.9, body_y: 0.35 },
            { t: 1.16, mouth_pucker: 1.18, mouth_form: -0.62, cheek: 1.0, head_z: -5.0, body_x: -0.45, body_y: 0.16 },
            { t: 1.42, mouth_pucker: 0.55, mouth_form: -0.26, cheek: 0.32, head_z: -2.0, body_x: -0.12, body_y: 0.05 },
            { t: 1.7, mouth_pucker: 0,    mouth_form: 0,    cheek: 0,   head_z: 0,    body_x: 0,    body_y: 0 },
        ],
    },

    // ===== 组合动作 =====

    excited_bounce: {
        duration: 2,
        priority: 2,
        blend: "additive",
        keyframes: [
            { t: 0.0,  head_y: 0,  body_y: 0,  eye_r_smile: 0.18, eye_l_smile: 0.18, mouth_form: 0.18, mouth_open: 0.04, cheek: 0.12 },
            { t: 0.3,  head_y: 5,  body_y: 3,  eye_r_smile: 0.45, eye_l_smile: 0.45, mouth_form: 0.42, mouth_open: 0.14, cheek: 0.28 },
            { t: 0.8,  head_y: -2, body_y: -5, eye_r_smile: 0.68, eye_l_smile: 0.68, mouth_form: 0.72, mouth_open: 0.28, cheek: 0.48 },
            { t: 1.0,  head_y: 3,  body_y: 2,  eye_r_smile: 0.56, eye_l_smile: 0.56, mouth_form: 0.56, mouth_open: 0.18, cheek: 0.36 },
            { t: 1.5,  head_y: -1, body_y: 1,  eye_r_smile: 0.34, eye_l_smile: 0.34, mouth_form: 0.36, mouth_open: 0.1, cheek: 0.2 },
            { t: 2.0,  head_y: 0,  body_y: 0,  eye_r_smile: 0,    eye_l_smile: 0,    mouth_form: 0,    mouth_open: 0,    cheek: 0 },
        ],
    },

    // ===== 静态姿态（持续直到被清除）=====
    // duration = -1 表示持续播放，需要手动 stop

    listening: {
        duration: -1,
        priority: 1,
        blend: "additive",
        keyframes: [
            { t: 0.0, head_z: 0, head_y: 0 },
            { t: 0.4, head_z: 6, head_y: 2 },
        ],
    },
};

/**
 * 获取所有动作名称
 */
export function getAllActionNames() {
    return Object.keys(ACTION_LIBRARY);
}
