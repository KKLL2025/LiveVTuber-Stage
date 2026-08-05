import { initFrontend } from './app.js';

initFrontend({
    clientRole: 'stage',
    audioEnabled: true,
    selectors: {
        canvas: '#live2d-canvas',
        feed: '#message-feed',
        subtitleBar: '#subtitle-bar',
        subtitleText: '#subtitle-text',
        subtitleName: '#subtitle-name',
    },
    live2dLayout: {
        x: 0.43,
        y: 1.44,
        scale: 1.35,
    },
    enableDebugToggle: true,
    autoRequestStatus: false,
});
