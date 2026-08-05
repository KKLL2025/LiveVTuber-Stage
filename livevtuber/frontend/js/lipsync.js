/**
 * lipsync.js — 口型同步 V1（音量驱动）
 * 
 * 从音频播放中提取 RMS 音量 → 映射到 mouth_open 值
 * 运行在前端，和音频播放精确同步。
 * 
 * 使用方式：
 *   const lipsync = new LipSync();
 *   const mouthOpen = lipsync.getCurrentMouthOpen();  // 每帧调用
 *   lipsync.playFromBase64(base64Data, 'wav');         // 播放音频
 *   lipsync.playFromUrl('./assets/demo-audio/demo-01.wav'); // 播放本地音频
 */

export class LipSync {
    constructor() {
        this.audioContext = null;    // 延迟创建（需用户交互后才能 resume）
        this.analyser = null;
        this.gainNode = null;
        this.isPlaying = false;
        this.currentSource = null;

        // 口型平滑参数
        this._currentMouth = 0;      // 当前平滑后的值
        this._targetMouth = 0;       // 目标值
        this._smoothUp = 0.4;       // 张嘴速度（越大越快）
        this._smoothDown = 0.6;     // 闭嘴速度（越小越慢，更自然）

        // 频率数据缓冲区
        this._freqData = null;

        // 音频开始/结束回调
        this.onStarted = null;
        this.onEnded = null;
    }

    /**
     * 确保 AudioContext 已创建并激活
     */
    _ensureContext() {
        if (!this.audioContext) {
            this.audioContext = new (window.AudioContext || window.webkitAudioContext)();
            this.analyser = this.audioContext.createAnalyser();
            this.analyser.fftSize = 256;
            this.analyser.smoothingTimeConstant = 0.05;
            this.gainNode = this.audioContext.createGain();
            this.gainNode.connect(this.audioContext.destination);
            this.analyser.connect(this.gainNode);
            this._freqData = new Uint8Array(this.analyser.frequencyBinCount);
        }
        // 用户交互后 resume
        if (this.audioContext.state === 'suspended') {
            this.audioContext.resume();
        }
    }

    /**
     * 播放 base64 编码的音频
     * @param {string} base64Data - base64 编码的音频数据
     * @param {string} format - 音频格式 'wav'/'mp3'/'pcm'
     * @returns {Promise<void>}
     */
    async playFromBase64(base64Data, format = 'wav') {
        this._ensureContext();

        // 停止当前播放
        this.stop();

        try {
            // base64 → ArrayBuffer
            const binaryString = atob(base64Data);
            const bytes = new Uint8Array(binaryString.length);
            for (let i = 0; i < binaryString.length; i++) {
                bytes[i] = binaryString.charCodeAt(i);
            }

            let audioBuffer;

            if (format === 'pcm' || format === 'pcm16') {
                // PCM16 原始数据：手动构建 AudioBuffer
                // 假设 24000Hz 采样率, 单声道, 16bit
                const sampleRate = 24000;
                const int16 = new Int16Array(bytes.buffer);
                audioBuffer = this.audioContext.createBuffer(1, int16.length, sampleRate);
                const channelData = audioBuffer.getChannelData(0);
                for (let i = 0; i < int16.length; i++) {
                    channelData[i] = int16[i] / 32768.0;
                }
            } else {
                // wav/mp3: 让浏览器解码
                audioBuffer = await this.audioContext.decodeAudioData(bytes.buffer.slice(0));
            }

            await this._playAudioBuffer(audioBuffer);

        } catch (e) {
            console.error('[LipSync] 播放失败:', e);
            this.isPlaying = false;
        }
    }

    /**
     * 播放本地或远程音频 URL，用于录屏 demo 的预生成语音。
     * @param {string} url
     * @returns {Promise<number>} 音频时长（秒），失败时返回 0
     */
    async playFromUrl(url) {
        this._ensureContext();
        this.stop();

        try {
            const response = await fetch(url, { cache: 'force-cache' });
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const arrayBuffer = await response.arrayBuffer();
            const audioBuffer = await this.audioContext.decodeAudioData(arrayBuffer.slice(0));
            return await this._playAudioBuffer(audioBuffer);
        } catch (e) {
            console.error('[LipSync] URL 播放失败:', url, e);
            this.isPlaying = false;
            return 0;
        }
    }

    _playAudioBuffer(audioBuffer) {
        return new Promise((resolve) => {
            const duration = audioBuffer.duration || 0;

            // 创建播放源
            this.currentSource = this.audioContext.createBufferSource();
            this.currentSource.buffer = audioBuffer;
            this.currentSource.connect(this.analyser);

            this.currentSource.onended = () => {
                this.isPlaying = false;
                this.currentSource = null;
                this._targetMouth = 0;
                console.log('[LipSync] 音频播放结束');
                if (this.onEnded) this.onEnded();
                resolve(duration);
            };

            if (this.onStarted) this.onStarted(duration);
            this.currentSource.start(0);
            this.isPlaying = true;
            console.log(`[LipSync] 开始播放, 时长: ${duration.toFixed(1)}s, 采样率: ${audioBuffer.sampleRate}`);
        });
    }

    /**
     * 停止当前播放
     */
    stop() {
        if (this.currentSource) {
            try {
                // 手动停止不等于自然播放完成，不能触发 audio_ended。
                this.currentSource.onended = null;
                this.currentSource.stop();
            } catch (e) {
                // 可能已停止
            }
            this.currentSource = null;
        }
        this.isPlaying = false;
        this._targetMouth = 0;
        this._currentMouth = 0;
    }

    /**
     * 获取当前帧的 mouth_open 值（每帧调用）
     * @returns {number} 0~1 范围的嘴巴张开程度
     */
    getCurrentMouthOpen() {
        if (!this.isPlaying || !this.analyser || !this._freqData) {
            // 没在播放时平滑闭嘴
            this._targetMouth = 0;
            this._currentMouth += (this._targetMouth - this._currentMouth) * this._smoothDown;
            if (this._currentMouth < 0.01) this._currentMouth = 0;
            return this._currentMouth;
        }

        // 获取频率数据
        this.analyser.getByteFrequencyData(this._freqData);

        // 计算 RMS（只用低频部分 0~4000Hz，人声集中区）
        const voiceBins = Math.min(this._freqData.length, 32); // 约前 4000Hz
        let sum = 0;
        for (let i = 0; i < voiceBins; i++) {
            const v = this._freqData[i] / 255;
            sum += v * v;
        }
        const rms = Math.sqrt(sum / voiceBins);

        // 映射到嘴巴张开度
        // RMS 一般在 0~0.5 范围，乘以增益映射到 0~1
        this._targetMouth = Math.min(rms * 2.0, 1.0);

        // 平滑插值：张嘴快、闭嘴慢（更自然）
        const smooth = this._targetMouth > this._currentMouth
            ? this._smoothUp
            : this._smoothDown;
        this._currentMouth += (this._targetMouth - this._currentMouth) * smooth;

        return this._currentMouth;
    }

    /**
     * 设置音量
     * @param {number} volume 0~1
     */
    setVolume(volume) {
        if (this.gainNode) {
            this.gainNode.gain.value = Math.max(0, Math.min(1, volume));
        }
    }
}
