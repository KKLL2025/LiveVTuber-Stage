import { initFrontend } from './app.js';

initFrontend({
    clientRole: 'studio',
    audioEnabled: false,
    selectors: {
        canvas: '#live2d-canvas',
        feed: '#message-feed',
        subtitleBar: '#subtitle-bar',
        subtitleText: '#subtitle-text',
        subtitleName: '#subtitle-name',
        status: '#status',
        form: '#composer-form',
        variant: '#message-variant',
        user: '#message-user',
        input: '#user-input',
        injectButton: '#inject-btn',
        clearFeedButton: '#clear-feed-btn',
        commandButtons: '[data-command]',
        presetButtons: '[data-preset]',
        commandOutput: '#command-output',
        summaryConnection: '#summary-connection',
        summaryAttention: '#summary-attention',
        summaryQueue: '#summary-queue',
        summaryThought: '#summary-thought',
    },
    live2dLayout: {
        x: 0.5,
        y: 1.2,
        scale: 1.0,
    },
    enableDebugToggle: true,
    autoRequestStatus: true,
});
