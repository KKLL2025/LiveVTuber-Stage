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

export async function initFrontend(config) {
    const state = {
        config,
        pageId: createPageId(),
        channel: typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(UI_CHANNEL_NAME) : null,
        live2dManager: null,
        wsClient: null,
        lipSync: null,
        subtitleTimer: null,
        microExpressionTimer: null,
        debugEnabled: false,
        elements: collectElements(config.selectors),
    };

    bindUiChannel(state);
    bindLocalControls(state);
    bindKeyboardTests(state);

    await initLive2D(state);
    initWebSocket(state);

    if (config.autoRequestStatus) {
        window.setTimeout(() => requestCommand(state, 'status'), 900);
    }
    return state;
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
    state.lipSync.onEnded = () => {
        if (state.wsClient && state.wsClient.ws && state.wsClient.ws.readyState === WebSocket.OPEN) {
            state.wsClient.send({ type: 'audio_ended' });
        }
    };
    state.live2dManager.setLipSyncSource(() => state.lipSync.getCurrentMouthOpen());
}

function initWebSocket(state) {
    state.wsClient = new WSClient('ws://127.0.0.1:8765');
    state.wsClient.onMessage = (data) => handleServerMessage(state, data);
    state.wsClient.onStatusChange = (connected) => updateConnectionStatus(state, connected);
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
            if (data.data) {
                state.lipSync?.playFromBase64(data.data, data.format || 'wav');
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
