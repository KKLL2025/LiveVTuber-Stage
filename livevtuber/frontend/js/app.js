import { Live2DManager } from './live2d_manager.js';
import { WSClient } from './ws_client.js';
import { LipSync } from './lipsync.js';

const UI_CHANNEL_NAME = 'livevtuber-stage-ui';
const MAX_FEED_ITEMS = 7;
const FEED_REMOVE_DELAY_MS = 220;
const FEED_TTL_MS = {
    normal: 12000,
    system: 10000,
    gift: 15000,
    captain: 16000,
    admiral: 17000,
    viceroy: 18000,
};

const FEED_VARIANTS = {
    normal: { badge: '弹幕' },
    system: { badge: '事件' },
    gift: { badge: '礼物' },
    captain: { badge: '舰长' },
    admiral: { badge: '提督' },
    viceroy: { badge: '总督' },
};

const TEST_EMOTIONS = {
    '1': {
        name: 'happy',
        params: { eye_r_smile: 0.9, eye_l_smile: 0.9, eye_r_open: 0.56, eye_l_open: 0.56, mouth_form: 1.02, mouth_open: 0.2, brow_r_y: 0.14, brow_l_y: 0.14, brow_r_angle: 0.05, brow_l_angle: 0.05, cheek: 0.56, head_z: -1.0, head_y: 0.6 },
        mod: { idle_amplitude: 1.3, idle_speed: 1.2 },
        flutter: { amplitude: 0.15, speed: 0.9 },
    },
    '2': {
        name: 'sad',
        params: { eye_r_open: 0.42, eye_l_open: 0.42, eye_r_smile: 0, eye_l_smile: 0, eye_ball_y: -0.32, mouth_form: -0.42, mouth_open: 0.12, brow_r_y: -0.32, brow_l_y: -0.32, brow_r_angle: 0.34, brow_l_angle: -0.34, cheek: 0.18, head_y: -6, head_z: -5, body_x: -1.8 },
        mod: { idle_amplitude: 0.5, idle_speed: 0.6 },
        flutter: { amplitude: 0.06, speed: 0.4 },
    },
    '3': {
        name: 'excited',
        params: { eye_r_open: 1.0, eye_l_open: 1.0, eye_r_smile: 0.5, eye_l_smile: 0.5, mouth_form: 0.9, mouth_open: 0.35, brow_r_y: 0.7, brow_l_y: 0.7, brow_r_angle: 0.3, brow_l_angle: 0.3, cheek: 0.5, head_y: 3 },
        mod: { idle_amplitude: 1.8, idle_speed: 1.5 },
        flutter: { amplitude: 0.2, speed: 1.3 },
    },
    '4': {
        name: 'shy',
        params: { eye_r_open: 0.42, eye_l_open: 0.42, eye_r_smile: 0.42, eye_l_smile: 0.42, eye_ball_x: -0.42, eye_ball_y: -0.22, mouth_form: 0.22, mouth_open: 0.03, brow_r_y: -0.28, brow_l_y: -0.28, brow_r_angle: -0.22, brow_l_angle: -0.22, cheek: 1.05, head_z: -12, head_y: -4.5, body_x: -2.6 },
        mod: { idle_amplitude: 0.7, idle_speed: 0.8 },
        flutter: { amplitude: 0.1, speed: 0.7 },
    },
    '5': {
        name: 'angry',
        params: { eye_r_open: 0.72, eye_l_open: 0.72, eye_r_smile: 0, eye_l_smile: 0, brow_r_y: -1.0, brow_l_y: -1.0, brow_r_angle: -0.82, brow_l_angle: -0.82, mouth_form: -0.78, mouth_press: 0.95, mouth_open: 0.02, cheek: 0.08, head_y: 4.5, head_z: 1.5, body_x: 0.8 },
        mod: { idle_amplitude: 1.2, idle_speed: 1.1 },
        flutter: { amplitude: 0.12, speed: 1.1 },
    },
    '6': {
        name: 'surprised',
        params: { eye_r_open: 1.0, eye_l_open: 1.0, eye_r_smile: 0, eye_l_smile: 0, brow_r_y: 0.9, brow_l_y: 0.9, brow_r_angle: 0.4, brow_l_angle: 0.4, mouth_open: 0.5, mouth_form: 0.2, head_y: 3, body_x: -1.5 },
        mod: { idle_amplitude: 1.4, idle_speed: 1.3 },
        flutter: { amplitude: 0.18, speed: 1.2 },
    },
    '7': {
        name: 'thinking',
        params: { eye_r_open: 0.68, eye_l_open: 0.68, eye_r_smile: 0, eye_l_smile: 0, eye_ball_x: -0.12, eye_ball_y: 0.18, brow_r_y: 0.08, brow_l_y: -0.04, brow_r_angle: 0.06, brow_l_angle: -0.02, mouth_form: 0.08, mouth_open: 0, head_z: -10, head_y: 2.5 },
        mod: { idle_amplitude: 0.7, idle_speed: 0.8 },
        flutter: { amplitude: 0.1, speed: 0.5 },
    },
    '8': {
        name: 'empathy',
        params: { eye_r_smile: 0.35, eye_l_smile: 0.35, eye_r_open: 0.8, eye_l_open: 0.8, mouth_form: 0.4, mouth_open: 0.05, brow_r_y: -0.2, brow_l_y: -0.2, brow_r_angle: -0.15, brow_l_angle: -0.15, cheek: 0.15, head_z: 8, head_y: -2 },
        mod: { idle_amplitude: 0.8, idle_speed: 0.9 },
        flutter: { amplitude: 0.08, speed: 0.6 },
    },
    '9': {
        name: 'love',
        params: { eye_r_smile: 0.9, eye_l_smile: 0.9, eye_r_open: 0.7, eye_l_open: 0.7, mouth_form: 0.85, mouth_open: 0.1, brow_r_y: 0.3, brow_l_y: 0.3, brow_r_angle: 0.2, brow_l_angle: 0.2, cheek: 0.9, head_z: 8, head_y: -2, body_x: 1.5 },
        mod: { idle_amplitude: 1.2, idle_speed: 1.1 },
        flutter: { amplitude: 0.12, speed: 0.8 },
    },
    '0': {
        name: 'neutral',
        params: { eye_r_smile: 0, eye_l_smile: 0, eye_r_open: 1.0, eye_l_open: 1.0, mouth_form: 0, mouth_open: 0, brow_r_y: 0, brow_l_y: 0, brow_r_angle: 0, brow_l_angle: 0, cheek: 0, head_z: 0 },
        mod: { idle_amplitude: 1.0, idle_speed: 1.0 },
        flutter: { amplitude: 0.08, speed: 0.6 },
    },
};

const TEST_ACTIONS = {
    q: 'nod',
    w: 'shake_head',
    e: 'tilt_head',
    r: 'lean_forward',
    t: 'sigh',
    y: 'pout',
    u: 'excited_bounce',
    i: 'lean_back',
    o: 'blink_surprised',
};

const PRESET_EVENTS = {
    normal: () => ({
        variant: 'normal',
        user: '薄荷奶盖',
        text: '今天这个舞台质感很对，像真的直播间了。',
    }),
    system: () => ({
        variant: 'system',
        user: '系统',
        text: '观众 月色河流 进入直播间',
    }),
    gift: () => ({
        variant: 'gift',
        user: '莓莓打call中',
        text: '赠送 血月玫瑰 x50',
    }),
    captain: () => ({
        variant: 'captain',
        user: '夜航星',
        text: '舰长到场，今天也来陪你直播。',
    }),
    admiral: () => ({
        variant: 'admiral',
        user: '糖雾指挥官',
        text: '提督弹幕：今天状态很好，继续保持。',
    }),
    viceroy: () => ({
        variant: 'viceroy',
        user: '绯月总督',
        text: '总督弹幕：今晚的舞台光效和字幕条已经能上播了。',
    }),
};

const DEMO_SHOWCASE_TIMELINE = [
    {
        at: 0,
        audio: './assets/demo-audio/demo-01.wav',
        run: (state) => {
            clearFeed(state);
            applyDemoEmotion(state, '0');
            emitLocalSubtitle(state, '晚上好，欢迎来到小莓的歌回直播间。今天跑一遍完整舞台流程。', 'speech', '小莓');
        },
    },
    {
        at: 1800,
        feed: { variant: 'system', user: '系统', text: '月色河流 进入直播间' },
        emotion: '8',
        action: 'tilt_head',
    },
    {
        at: 3600,
        feed: { variant: 'normal', user: '薄荷奶盖', text: '今天这个直播间背景好漂亮，弹幕框也终于不像临时页面了。' },
        subtitle: '这次重点展示舞台、弹幕、字幕和 Live2D 表现。',
        audio: './assets/demo-audio/demo-02.wav',
        emotion: '1',
        action: 'nod',
    },
    {
        at: 7600,
        feed: { variant: 'gift', user: '甜心软糖喵', text: '送出 小心心 x30' },
        subtitle: '谢谢小心心，我先放进今天的开心缓存里。',
        audio: './assets/demo-audio/demo-03.wav',
        emotion: '9',
        action: 'excited_bounce',
    },
    {
        at: 11800,
        feed: { variant: 'captain', user: '黑巧克力骑士', text: '舰长到场，今天也来陪你直播。' },
        subtitle: '舰长欢迎回来，你一来弹幕区就热闹了。',
        audio: './assets/demo-audio/demo-04.wav',
        emotion: '1',
        action: 'lean_forward',
    },
    {
        at: 16000,
        feed: { variant: 'admiral', user: '糖雾指挥官', text: '提督弹幕：能不能展示一下长文本会不会溢出？' },
        subtitle: '长文本测试：字号会自动缩小，不会溢出弹幕框。',
        audio: './assets/demo-audio/demo-05.wav',
        emotion: '7',
        action: 'tilt_head',
    },
    {
        at: 20200,
        feed: {
            variant: 'viceroy',
            user: '绯月总督',
            text: '总督弹幕：今晚的舞台光效、前景遮挡、字幕层级和弹幕消失动画都一起看一下。',
        },
        subtitle: '现在快速刷一组互动，看看不同弹幕类型。',
        audio: './assets/demo-audio/demo-06.wav',
        emotion: '6',
        action: 'blink_surprised',
    },
    {
        at: 24800,
        run: (state) => runDemoFeedBurst(state),
    },
    {
        at: 28600,
        subtitle: '弹幕多时，队列会优先回应礼物和舰长。',
        audio: './assets/demo-audio/demo-07.wav',
        emotion: '3',
        action: 'excited_bounce',
    },
    {
        at: 33500,
        feed: { variant: 'normal', user: '深夜观众', text: '如果没人说话的时候，主播会自己想事情吗？' },
        subtitle: '（会的。安静时，我也会把刚才的互动留在心里。）',
        subtitleMode: 'thought',
        audio: './assets/demo-audio/demo-08.wav',
        emotion: '8',
        action: 'sigh',
    },
    {
        at: 39000,
        feed: { variant: 'normal', user: '星尘汽水', text: '那你现在在想什么？' },
        subtitle: '我在想，被看见的不只是画面，也包括慢慢累积的记忆。',
        audio: './assets/demo-audio/demo-09.wav',
        emotion: '8',
        action: 'tilt_head',
    },
    {
        at: 44400,
        feed: { variant: 'gift', user: '草莓奶泡', text: '送出 血月玫瑰 x99' },
        subtitle: '哇，血月玫瑰！今晚的收尾突然隆重起来了。',
        audio: './assets/demo-audio/demo-10.wav',
        emotion: '9',
        action: 'excited_bounce',
    },
    {
        at: 49500,
        feed: { variant: 'normal', user: '录屏检查员', text: '字幕框现在在桌面上层，人物也没有奇怪地被截断。' },
        subtitle: '这就是最终舞台层级：人物、桌面和字幕都对齐了。',
        audio: './assets/demo-audio/demo-11.wav',
        emotion: '1',
        action: 'nod',
    },
    {
        at: 54800,
        subtitle: '今天的 demo 到这里，感谢看到这里。',
        audio: './assets/demo-audio/demo-12.wav',
        emotion: '1',
        action: 'lean_forward',
    },
    {
        at: 61000,
        run: (state) => {
            applyDemoEmotion(state, '0');
            state.live2dManager?.stopAction();
        },
    },
];

const DEMO_BURST_EVENTS = [
    { variant: 'normal', user: '小熊软糖', text: '新歌预告！！期待住了' },
    { variant: 'system', user: '系统', text: '薄荷小兔 关注了直播间' },
    { variant: 'normal', user: '很长名字的观众正在测试昵称截断', text: '这是一条特别特别长的普通弹幕，用来确认文字不会冲出弹幕框，也不会盖住徽章和装饰。' },
    { variant: 'gift', user: '粉色海豚', text: '送出 玫瑰星灯 x12' },
    { variant: 'captain', user: '夜航星', text: '舰长弹幕在紫色框里，层级和装饰都挺明显。' },
    { variant: 'admiral', user: '糖雾指挥官', text: '提督弹幕用于测试高级互动样式。' },
    { variant: 'viceroy', user: '绯月总督', text: '总督弹幕压轴出现，看看高亮和消失动画。' },
    { variant: 'normal', user: '路过的猫耳控', text: '这一轮刷屏看起来很像真的直播了。' },
];

export async function initFrontend(config) {
    const state = {
        config,
        pageId: createPageId(),
        channel: typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(UI_CHANNEL_NAME) : null,
        live2dManager: null,
        wsClient: null,
        lipSync: null,
        currentAudioItemId: null,
        subtitleTimer: null,
        microExpressionTimer: null,
        demoTimers: [],
        demoRunning: false,
        demoRunId: 0,
        debugEnabled: false,
        elements: collectElements(config.selectors),
    };

    bindUiChannel(state);
    bindLocalControls(state);
    bindKeyboardTests(state);

    try {
        await initLive2D(state);
    } catch (error) {
        showLive2DSetupNotice(state, error);
        const detail = error instanceof Error ? error.message : String(error);
        console.warn(`[Live2D] ${detail}`);
    }
    initWebSocket(state);

    if (config.autoRequestStatus) {
        window.setTimeout(() => requestCommand(state, 'status'), 900);
    }
    installDemoControls(state);
    if (shouldAutoRunDemo(config)) {
        window.setTimeout(() => startDemoShowcase(state), 1200);
    }
    return state;
}

function showLive2DSetupNotice(state, error) {
    const canvas = state.elements.canvas;
    const container = canvas?.parentElement;
    if (!container || container.querySelector('[data-live2d-setup-notice]')) return;

    const notice = document.createElement('section');
    notice.className = 'runtime-setup-notice';
    notice.dataset.live2dSetupNotice = 'true';
    notice.setAttribute('role', 'status');

    const title = document.createElement('strong');
    title.className = 'runtime-setup-notice__title';
    title.textContent = 'Live2D 尚未就绪';

    const detail = document.createElement('p');
    detail.className = 'runtime-setup-notice__detail';
    detail.textContent = error instanceof Error ? error.message : String(error);

    const guide = document.createElement('a');
    guide.className = 'runtime-setup-notice__link';
    guide.href = './lib/README.md';
    guide.target = '_blank';
    guide.rel = 'noreferrer';
    guide.textContent = '查看 Core 准备说明';

    notice.append(title, detail, guide);
    container.append(notice);
}

function collectElements(selectors) {
    const elements = {};
    for (const [name, selector] of Object.entries(selectors || {})) {
        if (name.endsWith('Buttons')) {
            elements[name] = selector ? document.querySelectorAll(selector) : [];
            continue;
        }
        elements[name] = selector ? document.querySelector(selector) : null;
    }
    return elements;
}

async function initLive2D(state) {
    const canvas = state.elements.canvas;
    if (!canvas) return;

    state.live2dManager = new Live2DManager(canvas, {
        modelPath: state.config.live2dModelPath,
    });
    if (state.config.live2dLayout) {
        state.live2dManager.setSceneLayout(state.config.live2dLayout);
    }
    window.live2dManager = state.live2dManager;
    await state.live2dManager.init();

    state.lipSync = new LipSync();
    state.lipSync.onStarted = (duration) => {
        if (!state.config.audioEnabled || !state.currentAudioItemId) return;
        if (state.wsClient && state.wsClient.ws && state.wsClient.ws.readyState === WebSocket.OPEN) {
            state.wsClient.send({
                type: 'audio_started',
                queue_item_id: state.currentAudioItemId,
                duration,
            });
        }
    };
    state.lipSync.onEnded = () => {
        const queueItemId = state.currentAudioItemId;
        state.currentAudioItemId = null;
        if (!state.config.audioEnabled || !queueItemId) return;
        if (state.wsClient && state.wsClient.ws && state.wsClient.ws.readyState === WebSocket.OPEN) {
            state.wsClient.send({
                type: 'audio_ended',
                queue_item_id: queueItemId,
            });
        }
    };
    state.live2dManager.setLipSyncSource(() => state.lipSync.getCurrentMouthOpen());
}

function initWebSocket(state) {
    state.wsClient = new WSClient('ws://127.0.0.1:8765');
    state.wsClient.onMessage = (data) => handleServerMessage(state, data);
    state.wsClient.onStatusChange = (connected) => {
        updateConnectionStatus(state, connected);
        if (connected) {
            state.wsClient.send({
                type: 'client_hello',
                role: state.config.clientRole || 'studio',
            });
        }
    };
    state.wsClient.connect();
}

function bindUiChannel(state) {
    if (!state.channel) return;

    state.channel.onmessage = (event) => {
        const message = event.data;
        if (!message || message.sourceId === state.pageId) return;

        if (message.type === 'feed_item') {
            pushFeedItem(state, message.payload);
        }
        if (message.type === 'clear_feed') {
            clearFeed(state);
        }
        if (message.type === 'subtitle_preview') {
            renderSubtitle(state, message.payload?.text || '', message.payload?.mode || 'speech', message.payload?.speakerName || '小莓');
        }
    };
}

function bindLocalControls(state) {
    if (state.elements.form) {
        state.elements.form.addEventListener('submit', (event) => {
            event.preventDefault();
            const payload = collectComposerPayload(state);
            if (!payload.text) return;
            sendToCharacter(state, payload);
            state.elements.input.value = '';
        });
    }

    if (state.elements.injectButton) {
        state.elements.injectButton.addEventListener('click', () => {
            const payload = collectComposerPayload(state);
            if (!payload.text) return;
            injectFeedItem(state, payload);
            state.elements.input.value = '';
        });
    }

    if (state.elements.clearFeedButton) {
        state.elements.clearFeedButton.addEventListener('click', () => {
            clearFeed(state);
            broadcastUiEvent(state, 'clear_feed');
        });
    }

    if (state.elements.commandButtons?.length) {
        for (const button of state.elements.commandButtons) {
            button.addEventListener('click', () => requestCommand(state, button.dataset.command || ''));
        }
    }

    if (state.elements.presetButtons?.length) {
        for (const button of state.elements.presetButtons) {
            button.addEventListener('click', () => runPreset(state, button.dataset.preset || ''));
        }
    }
}

function bindKeyboardTests(state) {
    window.addEventListener('keydown', (event) => {
        const activeTag = document.activeElement?.tagName;
        if (activeTag === 'INPUT' || activeTag === 'TEXTAREA' || activeTag === 'SELECT') return;

        const emotion = TEST_EMOTIONS[event.key];
        if (emotion && state.live2dManager) {
            state.live2dManager.setEmotionParams(emotion.params, 0.5);
            state.live2dManager.setIdleModulation(emotion.mod);
            state.live2dManager.setFlutter(emotion.flutter);
            renderSubtitle(state, `[测试表情] ${emotion.name}`, 'system', '舞台测试');
            return;
        }

        const action = TEST_ACTIONS[event.key];
        if (action && state.live2dManager) {
            state.live2dManager.playAction(action);
            renderSubtitle(state, `[测试动作] ${action}`, 'system', '舞台测试');
            return;
        }

        if ((event.key === 'd' || event.key === 'D') && state.config.enableDebugToggle) {
            state.debugEnabled = !state.debugEnabled;
            console.log(`[debug] ${state.debugEnabled ? 'enabled' : 'disabled'}`);
        }

        if ((event.key === 'p' || event.key === 'P') && state.config.enableDebugToggle) {
            startDemoShowcase(state);
        }

        if (event.key === 'Escape' && state.demoRunning) {
            stopDemoShowcase(state);
        }
    });
}

function collectComposerPayload(state) {
    return normalizeEventPayload({
        variant: state.elements.variant?.value || 'normal',
        user: state.elements.user?.value?.trim() || '观众A',
        text: state.elements.input?.value?.trim() || '',
    });
}

function sendToCharacter(state, payload) {
    state.wsClient?.send({
        type: 'user_input',
        text: payload.text,
    });
    injectFeedItem(state, payload);
}

function injectFeedItem(state, payload) {
    const normalized = normalizeEventPayload(payload);
    pushFeedItem(state, normalized);
    broadcastUiEvent(state, 'feed_item', normalized);
}

function requestCommand(state, command) {
    if (!command) return;
    state.wsClient?.send({
        type: 'command',
        command,
    });
}

function simulateLiveEvent(state, preset, payload) {
    if (!preset || !payload?.text) return;
    state.wsClient?.send({
        type: 'simulate_live_event',
        preset,
        payload,
    });
}

function handleServerMessage(state, data) {
    switch (data.type) {
        case 'state_change':
            if (data.modulation) {
                state.live2dManager?.setIdleModulation(data.modulation);
            }
            if (data.state === 'WAITING' && data.params && Object.keys(data.params).length > 0) {
                state.live2dManager?.setWaitingOverride(data.params, data.transition_time || 0.3);
            } else if (data.state !== 'WAITING') {
                state.live2dManager?.clearWaitingOverride(0.3);
            }
            updateSummaryState(state, { state: data.state, waitingType: data.waiting_type });
            break;

        case 'emotion_update':
            if (data.params) {
                const transitionTime = data.transition_time || 0.5;
                state.live2dManager?.clearWaitingOverride(transitionTime);
                state.live2dManager?.setEmotionParams(data.params, transitionTime);
            }
            if (data.modulation) {
                state.live2dManager?.setIdleModulation(data.modulation);
            }
            if (data.flutter) {
                state.live2dManager?.setFlutter(data.flutter);
            }
            break;

        case 'action_play':
            state.live2dManager?.playAction(data.action);
            break;

        case 'action_stop':
            state.live2dManager?.stopAction();
            break;

        case 'expression_trigger':
            state.live2dManager?.triggerExpression(data.expression, data.fade_time || 0.3);
            break;

        case 'expression_clear':
            state.live2dManager?.clearExpression(data.fade_time || 0.5);
            break;

        case 'display_text':
            renderSubtitle(state, data.text, data.speaker === 'self_talk' ? 'thought' : 'speech');
            break;

        case 'audio_play':
            if (state.config.audioEnabled && data.data && data.queue_item_id) {
                state.lipSync?.stop();
                state.currentAudioItemId = data.queue_item_id;
                const playback = state.lipSync?.playFromBase64(data.data, data.format || 'wav');
                playback?.catch((error) => {
                    console.error('[音频] 播放失败:', error);
                });
            }
            break;

        case 'micro_expression':
            handleMicroExpression(state, data);
            break;

        case 'self_talk':
            renderSubtitle(state, `（${data.text}）`, 'thought');
            break;

        case 'inner_state':
            updateInnerSummary(state, data);
            if (state.debugEnabled) console.log('[inner_state]', data);
            break;

        case 'attention_change':
            updateAttentionSummary(state, data);
            if (state.debugEnabled) console.log('[attention_change]', data);
            break;

        case 'command_result':
            renderCommandResult(state, data);
            break;

        case 'feed_event':
            pushFeedItem(state, {
                variant: data.variant || 'normal',
                user: data.user || '观众',
                text: data.text || '',
            });
            break;

        default:
            break;
    }
}

function runPreset(state, preset) {
    if (preset === 'burst') {
        runBurstPreset(state);
        return;
    }

    if (preset === 'subtitle') {
        emitLocalSubtitle(state, '这是字幕条测试，用来确认两行文本、边距和角色下方位置。', 'speech', '小莓');
        return;
    }

    const factory = PRESET_EVENTS[preset];
    if (!factory) return;
    simulateLiveEvent(state, preset, factory());
}

function emitLocalSubtitle(state, text, mode = 'speech', speakerName = '小莓') {
    renderSubtitle(state, text, mode, speakerName);
    broadcastUiEvent(state, 'subtitle_preview', {
        text,
        mode,
        speakerName,
    });
}

function runBurstPreset(state) {
    const queue = [
        'normal',
        'normal',
        'system',
        'captain',
        'normal',
        'gift',
        'admiral',
        'normal',
        'viceroy',
        'gift',
    ];

    queue.forEach((preset, index) => {
        window.setTimeout(() => {
            const factory = PRESET_EVENTS[preset];
            if (factory) simulateLiveEvent(state, preset, factory());
        }, index * 280);
    });
}

function installDemoControls(state) {
    window.livevtuberDemo = {
        start: () => startDemoShowcase(state),
        stop: () => stopDemoShowcase(state),
        clear: () => {
            stopDemoShowcase(state);
            clearFeed(state);
            renderSubtitle(state, '', 'speech', '小莓');
            state.elements.subtitleBar?.classList.add('is-hidden');
        },
    };
}

function shouldAutoRunDemo(config) {
    if (config.demoMode) return true;
    const params = new URLSearchParams(window.location.search);
    const demo = params.get('demo');
    return demo === 'auto' || demo === 'autoplay';
}

function startDemoShowcase(state) {
    stopDemoShowcase(state);
    state.demoRunning = true;
    state.demoRunId += 1;
    const runId = state.demoRunId;
    clearFeed(state);
    runDemoSequence(state, runId);
}

function stopDemoShowcase(state) {
    for (const timer of state.demoTimers) {
        window.clearTimeout(timer);
    }
    state.demoTimers = [];
    state.demoRunning = false;
    state.demoRunId += 1;
    state.lipSync?.stop();
}

async function runDemoSequence(state, runId) {
    for (const scene of DEMO_SHOWCASE_TIMELINE) {
        if (!isDemoRunActive(state, runId)) return;
        await runDemoScene(state, scene, runId);
        if (!isDemoRunActive(state, runId)) return;
        await waitForDemo(state, getDemoScenePause(scene), runId);
    }
    if (isDemoRunActive(state, runId)) {
        state.demoRunning = false;
        state.demoTimers = [];
    }
}

async function runDemoScene(state, scene, runId) {
    if (typeof scene.run === 'function') {
        scene.run(state);
    }
    if (scene.feed) {
        pushFeedItem(state, normalizeEventPayload(scene.feed));
    }
    if (scene.emotion) {
        applyDemoEmotion(state, scene.emotion);
    }
    if (scene.action) {
        state.live2dManager?.playAction(scene.action);
    }
    if (scene.subtitle) {
        emitLocalSubtitle(state, scene.subtitle, scene.subtitleMode || 'speech', scene.speakerName || '小莓');
    }
    if (scene.audio && state.lipSync) {
        await state.lipSync.playFromUrl(scene.audio);
        if (!isDemoRunActive(state, runId)) return;
    }
}

function runDemoFeedBurst(state) {
    DEMO_BURST_EVENTS.forEach((event, index) => {
        const timer = window.setTimeout(() => {
            pushFeedItem(state, normalizeEventPayload(event));
        }, index * 420);
        state.demoTimers.push(timer);
    });
}

function getDemoScenePause(scene) {
    if (scene.run && !scene.audio && !scene.subtitle) return 3600;
    if (scene.feed && !scene.subtitle && !scene.audio) return 1200;
    if (scene.audio) return 650;
    return 1400;
}

function waitForDemo(state, ms, runId) {
    return new Promise((resolve) => {
        const timer = window.setTimeout(resolve, ms);
        state.demoTimers.push(timer);
        if (!isDemoRunActive(state, runId)) {
            window.clearTimeout(timer);
            resolve();
        }
    });
}

function isDemoRunActive(state, runId) {
    return state.demoRunning && state.demoRunId === runId;
}

function applyDemoEmotion(state, key) {
    const emotion = TEST_EMOTIONS[key];
    if (!emotion || !state.live2dManager) return;
    state.live2dManager.setEmotionParams(emotion.params, 0.55);
    state.live2dManager.setIdleModulation(emotion.mod);
    state.live2dManager.setFlutter(emotion.flutter);
}

function handleMicroExpression(state, data) {
    if (!state.live2dManager) return;
    state.live2dManager.setWaitingOverride(data.params || {}, 0.2);

    if (state.microExpressionTimer) {
        window.clearTimeout(state.microExpressionTimer);
    }
    state.microExpressionTimer = window.setTimeout(() => {
        state.live2dManager?.clearWaitingOverride(0.4);
        state.microExpressionTimer = null;
    }, (data.duration || 0.8) * 1000);
}

function renderSubtitle(state, text, mode = 'speech', speakerName = '小莓') {
    const bar = state.elements.subtitleBar;
    const textEl = state.elements.subtitleText;
    if (!bar || !textEl) return;
    const nameTextEl = state.elements.subtitleName?.querySelector?.('.subtitle-name-text');
    const defaultSpeakerName = nameTextEl?.dataset.defaultName || nameTextEl?.textContent || state.elements.subtitleName?.textContent || speakerName;
    if (nameTextEl && !nameTextEl.dataset.defaultName) {
        nameTextEl.dataset.defaultName = defaultSpeakerName;
    }

    textEl.textContent = text || '';
    if (nameTextEl) {
        nameTextEl.textContent = speakerName;
    } else if (state.elements.subtitleName) {
        state.elements.subtitleName.textContent = speakerName;
    }

    bar.classList.remove('is-hidden', 'is-thought');
    if (mode === 'thought') {
        bar.classList.add('is-thought');
    }

    if (state.subtitleTimer) {
        window.clearTimeout(state.subtitleTimer);
    }

    const duration = mode === 'thought' ? 4500 : 9000;
    state.subtitleTimer = window.setTimeout(() => {
        bar.classList.add('is-hidden');
        textEl.textContent = '';
        if (nameTextEl) {
            nameTextEl.textContent = defaultSpeakerName;
        }
        state.subtitleTimer = null;
    }, duration);
}

function pushFeedItem(state, payload) {
    const feed = state.elements.feed;
    if (!feed || !payload?.text) return;

    const variant = FEED_VARIANTS[payload.variant] ? payload.variant : 'normal';
    const article = document.createElement('article');
    article.className = `feed-item is-${variant} ${getFeedTextSizeClass(payload)}`;

    const badge = document.createElement('span');
    badge.className = 'feed-badge';
    badge.textContent = FEED_VARIANTS[variant].badge;

    const main = document.createElement('div');
    main.className = 'feed-main';

    const user = document.createElement('span');
    user.className = 'feed-user';
    user.textContent = payload.user || '观众';

    const text = document.createElement('span');
    text.className = 'feed-text';
    text.textContent = payload.text;

    main.append(user, text);
    article.append(main, badge);

    feed.prepend(article);
    scheduleFeedRemoval(article, FEED_TTL_MS[variant] || FEED_TTL_MS.normal);
    while (feed.children.length > MAX_FEED_ITEMS) {
        removeFeedItem(feed.lastElementChild, true);
    }
}

function scheduleFeedRemoval(article, ttl) {
    if (!article) return;
    if (article._feedExpireTimer) {
        window.clearTimeout(article._feedExpireTimer);
    }
    article._feedExpireTimer = window.setTimeout(() => {
        removeFeedItem(article);
    }, ttl);
}

function getFeedTextSizeClass(payload) {
    const userLength = Array.from(payload?.user || '').length;
    const textLength = Array.from(payload?.text || '').length;
    const weightedLength = textLength + Math.ceil(userLength * 0.4);

    if (weightedLength > 64) return 'is-text-tiny';
    if (weightedLength > 42) return 'is-text-dense';
    if (weightedLength > 28) return 'is-text-long';
    return '';
}

function removeFeedItem(article, immediate = false) {
    if (!article || !article.parentNode) return;
    if (article._feedExpireTimer) {
        window.clearTimeout(article._feedExpireTimer);
        article._feedExpireTimer = null;
    }
    if (article._feedRemoveTimer) {
        window.clearTimeout(article._feedRemoveTimer);
        article._feedRemoveTimer = null;
    }
    if (immediate) {
        article.remove();
        return;
    }
    article.classList.add('is-expiring');
    article._feedRemoveTimer = window.setTimeout(() => {
        article.remove();
    }, FEED_REMOVE_DELAY_MS);
}

function normalizeEventPayload(payload) {
    return {
        variant: FEED_VARIANTS[payload?.variant] ? payload.variant : 'normal',
        user: payload?.user?.trim?.() || '观众',
        text: payload?.text?.trim?.() || '',
        timestamp: payload?.timestamp || Date.now(),
    };
}

function clearFeed(state) {
    if (!state.elements.feed) return;
    for (const item of state.elements.feed.querySelectorAll('.feed-item')) {
        removeFeedItem(item, true);
    }
    state.elements.feed.innerHTML = '';
}

function updateConnectionStatus(state, connected) {
    if (state.elements.status) {
        state.elements.status.textContent = connected ? '已连接' : '未连接';
        state.elements.status.classList.toggle('connected', connected);
        state.elements.status.classList.toggle('disconnected', !connected);
    }
    if (state.elements.summaryConnection) {
        state.elements.summaryConnection.textContent = connected ? '已连接到 ws://127.0.0.1:8765' : '未连接';
    }
}

function renderCommandResult(state, data) {
    if (state.elements.commandOutput) {
        state.elements.commandOutput.textContent = JSON.stringify(data.data, null, 2);
    }

    if (data.command === 'status') {
        const attention = data.data?.attention;
        const queue = data.data?.queue;
        const thought = data.data?.inner_state?.current_thought || data.data?.inner_state?.thought || '暂无';

        if (state.elements.summaryAttention) {
            state.elements.summaryAttention.textContent = attention?.mode || attention?.focus_mode || '待更新';
        }
        if (state.elements.summaryQueue) {
            state.elements.summaryQueue.textContent = formatQueueStats(queue);
        }
        if (state.elements.summaryThought) {
            state.elements.summaryThought.textContent = thought;
        }
    }
}

function updateSummaryState(state, info) {
    if (state.elements.summaryAttention && info.waitingType) {
        state.elements.summaryAttention.textContent = `${info.state} / ${info.waitingType}`;
    }
}

function updateInnerSummary(state, data) {
    if (state.elements.summaryThought) {
        state.elements.summaryThought.textContent = data.thought || data.current_thought || '暂无';
    }
}

function updateAttentionSummary(state, data) {
    if (state.elements.summaryAttention) {
        const focus = data.focus_text ? ` · ${data.focus_text}` : '';
        state.elements.summaryAttention.textContent = `${data.focus_type || data.mode || 'unknown'}${focus}`;
    }
}

function formatQueueStats(queue) {
    if (!queue || typeof queue !== 'object') return '待更新';
    const pending = queue.pending_count ?? queue.queue_size ?? queue.pending ?? '?';
    const speaking = queue.is_speaking ? '说话中' : '空闲';
    return `${speaking} / pending ${pending}`;
}

function broadcastUiEvent(state, type, payload = null) {
    state.channel?.postMessage({
        sourceId: state.pageId,
        type,
        payload,
    });
}

function createPageId() {
    if (globalThis.crypto?.randomUUID) {
        return globalThis.crypto.randomUUID();
    }
    return `page-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
