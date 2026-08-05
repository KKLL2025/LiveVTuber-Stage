/**
 * main.js — 前端主入口（Phase 3 更新）
 * 
 * Phase 3 新增消息类型：
 *   micro_expression: 微表情泄漏（小幅度、短持续时间的参数变化）
 *   self_talk:        自言自语（低音量 TTS + 嘟囔显示）
 *   inner_state:      内心状态（调试面板用）
 *   attention_change:  注意力变化（调试面板用）
 */
import { Live2DManager } from './live2d_manager.js';
import { WSClient } from './ws_client.js';
import { LipSync } from './lipsync.js';

// ========== 全局实例 ==========
let live2dManager = null;
let wsClient = null;
let lipSync = null;
let currentAudioItemId = null;

// ========== 调试面板状态 ==========
let debugEnabled = false;

// ========== 初始化 ==========
async function init() {
    console.log('[main] 初始化开始...');

    // 1. 初始化 Live2D 模型
    const canvas = document.getElementById('live2d-canvas');
    live2dManager = new Live2DManager(canvas);
    window.live2dManager = live2dManager;
    await live2dManager.init();
    console.log('[main] Live2D 模型加载完成');

    // 2. 初始化 WebSocket
    wsClient = new WSClient('ws://127.0.0.1:8765');
    wsClient.onMessage = handleServerMessage;
    wsClient.onStatusChange = (connected) => {
        updateConnectionStatus(connected);
        if (connected) {
            wsClient.send({ type: 'client_hello', role: 'stage' });
        }
    };
    wsClient.connect();

    // 3. 初始化口型同步
    lipSync = new LipSync();
    lipSync.onStarted = (duration) => {
        if (!currentAudioItemId) return;
        if (wsClient && wsClient.ws && wsClient.ws.readyState === WebSocket.OPEN) {
            wsClient.send({
                type: 'audio_started',
                queue_item_id: currentAudioItemId,
                duration,
            });
        }
    };
    lipSync.onEnded = () => {
        const queueItemId = currentAudioItemId;
        currentAudioItemId = null;
        if (!queueItemId) return;
        if (wsClient && wsClient.ws && wsClient.ws.readyState === WebSocket.OPEN) {
            wsClient.send({
                type: 'audio_ended',
                queue_item_id: queueItemId,
            });
        }
    };
    live2dManager.setLipSyncSource(() => lipSync.getCurrentMouthOpen());
    window.lipSync = lipSync;

    // 4. 绑定用户输入
    const input = document.getElementById('user-input');
    const sendBtn = document.getElementById('send-btn');

    sendBtn.addEventListener('click', () => {
        sendMessage(input.value);
        input.value = '';
    });

    input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            sendMessage(input.value);
            input.value = '';
        }
    });

    // ========== 表情测试模式 ==========
    const TEST_EMOTIONS = {
        '1': { name: 'happy',
            params: { eye_r_smile: 0.9, eye_l_smile: 0.9, eye_r_open: 0.56, eye_l_open: 0.56, mouth_form: 1.02, mouth_open: 0.2, brow_r_y: 0.14, brow_l_y: 0.14, brow_r_angle: 0.05, brow_l_angle: 0.05, cheek: 0.56, head_z: -1.0, head_y: 0.6 },
            mod: { idle_amplitude: 1.3, idle_speed: 1.2 },
            flutter: { amplitude: 0.15, speed: 0.9 } },
        '2': { name: 'sad',
            params: { eye_r_open: 0.42, eye_l_open: 0.42, eye_r_smile: 0, eye_l_smile: 0, eye_ball_y: -0.32, mouth_form: -0.42, mouth_open: 0.12, brow_r_y: -0.32, brow_l_y: -0.32, brow_r_angle: 0.34, brow_l_angle: -0.34, cheek: 0.18, head_y: -6, head_z: -5, body_x: -1.8 },
            mod: { idle_amplitude: 0.5, idle_speed: 0.6 },
            flutter: { amplitude: 0.06, speed: 0.4 } },
        '3': { name: 'excited',
            params: { eye_r_open: 1.0, eye_l_open: 1.0, eye_r_smile: 0.5, eye_l_smile: 0.5, mouth_form: 0.9, mouth_open: 0.35, brow_r_y: 0.7, brow_l_y: 0.7, brow_r_angle: 0.3, brow_l_angle: 0.3, cheek: 0.5, head_y: 3 },
            mod: { idle_amplitude: 1.8, idle_speed: 1.5 },
            flutter: { amplitude: 0.2, speed: 1.3 } },
        '4': { name: 'shy',
            params: { eye_r_open: 0.42, eye_l_open: 0.42, eye_r_smile: 0.42, eye_l_smile: 0.42, eye_ball_x: -0.42, eye_ball_y: -0.22, mouth_form: 0.22, mouth_open: 0.03, brow_r_y: -0.28, brow_l_y: -0.28, brow_r_angle: -0.22, brow_l_angle: -0.22, cheek: 1.05, head_z: -12, head_y: -4.5, body_x: -2.6 },
            mod: { idle_amplitude: 0.7, idle_speed: 0.8 },
            flutter: { amplitude: 0.1, speed: 0.7 } },
        '5': { name: 'angry',
            params: { eye_r_open: 0.72, eye_l_open: 0.72, eye_r_smile: 0, eye_l_smile: 0, brow_r_y: -1.0, brow_l_y: -1.0, brow_r_angle: -0.82, brow_l_angle: -0.82, mouth_form: -0.78, mouth_press: 0.95, mouth_open: 0.02, cheek: 0.08, head_y: 4.5, head_z: 1.5, body_x: 0.8 },
            mod: { idle_amplitude: 1.2, idle_speed: 1.1 },
            flutter: { amplitude: 0.12, speed: 1.1 } },
        '6': { name: 'surprised',
            params: { eye_r_open: 1.0, eye_l_open: 1.0, eye_r_smile: 0, eye_l_smile: 0, brow_r_y: 0.9, brow_l_y: 0.9, brow_r_angle: 0.4, brow_l_angle: 0.4, mouth_open: 0.5, mouth_form: 0.2, head_y: 3, body_x: -1.5 },
            mod: { idle_amplitude: 1.4, idle_speed: 1.3 },
            flutter: { amplitude: 0.18, speed: 1.2 } },
        '7': { name: 'thinking',
            params: { eye_r_open: 0.68, eye_l_open: 0.68, eye_r_smile: 0, eye_l_smile: 0, eye_ball_x: -0.12, eye_ball_y: 0.18, brow_r_y: 0.08, brow_l_y: -0.04, brow_r_angle: 0.06, brow_l_angle: -0.02, mouth_form: 0.08, mouth_open: 0, head_z: -10, head_y: 2.5 },
            mod: { idle_amplitude: 0.7, idle_speed: 0.8 },
            flutter: { amplitude: 0.1, speed: 0.5 } },
        '8': { name: 'empathy',
            params: { eye_r_smile: 0.35, eye_l_smile: 0.35, eye_r_open: 0.8, eye_l_open: 0.8, mouth_form: 0.4, mouth_open: 0.05, brow_r_y: -0.2, brow_l_y: -0.2, brow_r_angle: -0.15, brow_l_angle: -0.15, cheek: 0.15, head_z: 8, head_y: -2 },
            mod: { idle_amplitude: 0.8, idle_speed: 0.9 },
            flutter: { amplitude: 0.08, speed: 0.6 } },
        '9': { name: 'love',
            params: { eye_r_smile: 0.9, eye_l_smile: 0.9, eye_r_open: 0.7, eye_l_open: 0.7, mouth_form: 0.85, mouth_open: 0.1, brow_r_y: 0.3, brow_l_y: 0.3, brow_r_angle: 0.2, brow_l_angle: 0.2, cheek: 0.9, head_z: 8, head_y: -2, body_x: 1.5 },
            mod: { idle_amplitude: 1.2, idle_speed: 1.1 },
            flutter: { amplitude: 0.12, speed: 0.8 } },
        '0': { name: 'neutral',
            params: { eye_r_smile: 0, eye_l_smile: 0, eye_r_open: 1.0, eye_l_open: 1.0, mouth_form: 0, mouth_open: 0, brow_r_y: 0, brow_l_y: 0, brow_r_angle: 0, brow_l_angle: 0, cheek: 0, head_z: 0 },
            mod: { idle_amplitude: 1.0, idle_speed: 1.0 },
            flutter: { amplitude: 0.08, speed: 0.6 } },
    };

    window.addEventListener('keydown', (e) => {
        if (document.activeElement?.id === 'user-input') return;
        
        // 数字键：表情测试
        const emo = TEST_EMOTIONS[e.key];
        if (emo) {
            console.log(`[TEST] 手动触发表情: ${emo.name}`);
            live2dManager.setEmotionParams(emo.params, 0.5);
            live2dManager.setIdleModulation(emo.mod);
            live2dManager.setFlutter(emo.flutter);
            showDialogue(`[测试] ${emo.name}`);
        }

        // 字母键：动作测试
        const TEST_ACTIONS = {
            'q': 'nod', 'w': 'shake_head', 'e': 'tilt_head',
            'r': 'lean_forward', 't': 'sigh', 'y': 'pout',
            'u': 'excited_bounce', 'i': 'lean_back', 'o': 'blink_surprised',
        };
        const action = TEST_ACTIONS[e.key];
        if (action) {
            console.log(`[TEST] 手动触发动作: ${action}`);
            live2dManager.playAction(action);
            showDialogue(`[动作] ${action}`);
        }

        // D 键：切换调试面板
        if (e.key === 'd' || e.key === 'D') {
            debugEnabled = !debugEnabled;
            const panel = document.getElementById('debug-panel');
            if (panel) {
                panel.style.display = debugEnabled ? 'block' : 'none';
            }
            console.log(`[调试面板] ${debugEnabled ? '显示' : '隐藏'}`);
        }
    });

    console.log('[main] 测试模式已启用:');
    console.log('  表情: 数字键 1-9, 0=neutral');
    console.log('  动作: q=点头 w=摇头 e=歪头 r=前倾 t=叹气 y=嘟嘴 u=兴奋弹跳 i=后仰');
    console.log('  调试: D=切换调试面板');

    console.log('[main] 初始化完成 (Phase 3)');
}

// ========== 发送消息 ==========
function sendMessage(text) {
    if (!text.trim()) return;
    wsClient.send({
        type: 'user_input',
        text: text.trim()
    });
    console.log('[main] 发送:', text.trim());
}

// ========== 处理后端消息 ==========
function handleServerMessage(data) {
    // 只对非调试消息打印日志（调试消息太频繁）
    if (data.type !== 'inner_state' && data.type !== 'attention_change') {
        console.log('[main] 收到后端消息:', data.type);
    }

    switch (data.type) {
        case 'state_change':
            console.log(`[状态] ${data.state} ${data.waiting_type || ''}`);
            if (data.modulation) {
                live2dManager.setIdleModulation(data.modulation);
            }
            if (data.state === 'WAITING' && data.params && Object.keys(data.params).length > 0) {
                live2dManager.setWaitingOverride(data.params, data.transition_time || 0.3);
            } else if (data.state !== 'WAITING') {
                live2dManager.clearWaitingOverride(0.3);
            }
            break;

        case 'emotion_update':
            if (data.params) {
                const transTime = data.transition_time || 0.5;
                live2dManager.clearWaitingOverride(transTime);
                live2dManager.setEmotionParams(data.params, transTime);
            }
            if (data.modulation) {
                live2dManager.setIdleModulation(data.modulation);
            }
            if (data.flutter) {
                live2dManager.setFlutter(data.flutter);
            }
            break;

        case 'action_play':
            console.log(`[动作] ${data.action}`);
            live2dManager.playAction(data.action);
            break;

        case 'action_stop':
            live2dManager.stopAction();
            break;

        case 'expression_trigger':
            live2dManager.triggerExpression(data.expression, data.fade_time || 0.3);
            break;

        case 'expression_clear':
            live2dManager.clearExpression(data.fade_time || 0.5);
            break;

        case 'display_text':
            showDialogue(data.text, data.speaker || 'character');
            break;

        case 'audio_play':
            if (data.data && data.queue_item_id) {
                console.log('[音频] 收到音频数据，开始播放');
                lipSync.stop();
                currentAudioItemId = data.queue_item_id;
                lipSync.playFromBase64(data.data, data.format || 'wav');
            }
            break;

        // ========== Phase 3 新增消息类型 ==========

        case 'micro_expression':
            // 微表情泄漏：小幅度、短持续时间的参数变化
            handleMicroExpression(data);
            break;

        case 'self_talk':
            // 自言自语：显示嘟囔文字（区别于正常对话）
            console.log(`[自言自语] ${data.text}`);
            showSelfTalk(data.text);
            break;

        case 'inner_state':
            // 内心状态（调试面板）
            updateDebugPanel(data);
            break;

        case 'attention_change':
            // 注意力变化（调试面板）
            updateDebugAttention(data);
            break;

        default:
            // turn_info 等其他消息静默处理
            if (data.type !== 'turn_info' && data.type !== 'pong' && data.type !== 'command_result') {
                console.log('[main] 未知消息类型:', data.type);
            }
    }
}

// ========== Phase 3: 微表情处理 ==========

/**
 * 微表情泄漏：叠加一个短暂的参数偏移，持续一小段时间后自动消退。
 * 这是意识流引擎的核心外部表现之一。
 */
let _microExpressionTimer = null;

function handleMicroExpression(data) {
    const params = data.params || {};
    const duration = (data.duration || 0.8) * 1000; // 转为 ms

    console.log(`[微表情] ${data.leak_type || '未知'}, 持续 ${duration}ms`);

    // 用 waiting override 通道来实现微表情叠加
    // （微表情本质上是一个短暂的参数偏移，和 WAITING 偏移同理）
    live2dManager.setWaitingOverride(params, 0.2); // 快速淡入

    // 定时消退
    if (_microExpressionTimer) {
        clearTimeout(_microExpressionTimer);
    }
    _microExpressionTimer = setTimeout(() => {
        live2dManager.clearWaitingOverride(0.4); // 缓慢淡出
        _microExpressionTimer = null;
    }, duration);
}

// ========== Phase 3: 自言自语显示 ==========

function showSelfTalk(text) {
    const el = document.getElementById('dialogue');
    // 自言自语用不同样式：斜体 + 小字 + 半透明
    const span = document.createElement('span');
    span.style.fontStyle = 'italic';
    span.style.opacity = '0.6';
    span.style.fontSize = '0.9em';
    span.textContent = `（${text}）`;
    el.replaceChildren(span);
    el.style.display = 'block';
    clearTimeout(el._timer);
    el._timer = setTimeout(() => {
        el.style.display = 'none';
    }, 4000); // 自言自语显示时间比正常对话短
}

// ========== Phase 3: 调试面板 ==========

function updateDebugPanel(data) {
    if (!debugEnabled) return;
    const panel = document.getElementById('debug-panel');
    if (!panel) return;

    const emotions = data.emotions || {};
    const emotionStr = Object.entries(emotions)
        .map(([k, v]) => `${k}: ${v.toFixed(2)}`)
        .join(' | ');

    const content = document.createElement('div');
    content.style.fontSize = '11px';
    content.style.fontFamily = 'monospace';
    content.style.color = '#aaa';
    const title = document.createElement('b');
    title.textContent = '内心状态';
    content.append(title, document.createElement('br'));
    const lines = [
        `情绪: ${emotionStr || 'neutral'}`,
        `想法: ${data.thought || '...'}`,
        `无聊: ${(data.boredom || 0).toFixed(2)} | 投入: ${(data.engagement || 0).toFixed(2)}`,
        `注意力: ${data.attention_mode || '?'}`,
    ];
    lines.forEach((line, index) => {
        content.append(document.createTextNode(line));
        if (index < lines.length - 1) content.append(document.createElement('br'));
    });
    panel.replaceChildren(content);
}

function updateDebugAttention(data) {
    // 可选：在调试面板中显示注意力详情
    if (!debugEnabled) return;
    console.log(`[注意力] ${data.focus_type} ${data.focus_text || ''}`);
}

// ========== UI 辅助 ==========
function updateConnectionStatus(connected) {
    const el = document.getElementById('status');
    if (connected) {
        el.textContent = '已连接';
        el.className = 'connected';
    } else {
        el.textContent = '未连接';
        el.className = 'disconnected';
    }
}

function showDialogue(text, speaker) {
    const el = document.getElementById('dialogue');
    if (speaker === 'self_talk') {
        showSelfTalk(text);
        return;
    }
    el.textContent = text;
    el.style.display = 'block';
    clearTimeout(el._timer);
    el._timer = setTimeout(() => {
        el.style.display = 'none';
    }, 5000);
}

// ========== 启动 ==========
window.addEventListener('DOMContentLoaded', init);
