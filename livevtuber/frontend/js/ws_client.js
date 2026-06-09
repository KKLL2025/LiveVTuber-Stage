/**
 * ws_client.js — WebSocket 客户端
 * 连接 Python 后端，收发消息
 */
export class WSClient {
    constructor(url = 'ws://127.0.0.1:8765') {
        this.url = url;
        this.ws = null;
        this.onMessage = null;         // 收到消息回调
        this.onStatusChange = null;    // 连接状态变化回调
        this.reconnectDelay = 3000;
        this._reconnectTimer = null;
    }

    connect() {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) return;

        console.log('[WS] 正在连接...', this.url);
        this.ws = new WebSocket(this.url);

        this.ws.onopen = () => {
            console.log('[WS] 已连接');
            if (this.onStatusChange) this.onStatusChange(true);
            // 清除重连定时器
            if (this._reconnectTimer) {
                clearTimeout(this._reconnectTimer);
                this._reconnectTimer = null;
            }
        };

        this.ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                if (this.onMessage) this.onMessage(data);
            } catch (e) {
                console.error('[WS] 消息解析失败:', e);
            }
        };

        this.ws.onclose = () => {
            console.log('[WS] 连接断开');
            if (this.onStatusChange) this.onStatusChange(false);
            // 自动重连
            this._reconnectTimer = setTimeout(() => this.connect(), this.reconnectDelay);
        };

        this.ws.onerror = (err) => {
            console.error('[WS] 连接错误');
            // onclose 会随后触发，在那里重连
        };
    }

    send(data) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(data));
        } else {
            console.warn('[WS] 未连接，消息未发送');
        }
    }

    disconnect() {
        if (this._reconnectTimer) {
            clearTimeout(this._reconnectTimer);
        }
        if (this.ws) {
            this.ws.close();
        }
    }
}
