"""
tts_client.py — MiMo-V2-TTS 语音合成客户端

调用小米 MiMo TTS API，将文本+情感标签转为音频。
返回 base64 编码的 wav 音频数据。

使用方式：
    from action.tts_client import TTSClient
    tts = TTSClient()  # 自动从 .env 读取 MIMO_API_KEY
    audio_b64 = await tts.synthesize("你好呀！", emotion="happy")
"""

import os
import re
import asyncio
import aiohttp
from dotenv import load_dotenv

load_dotenv()


class TTSClient:
    """MiMo-V2.5-TTS 语音合成客户端"""

    API_URL = "https://api.xiaomimimo.com/v1/chat/completions"
    MODEL = "mimo-v2.5-tts"

    # 情感标签 -> MiMo style 标签
    # MiMo V2.5 TTS 使用括号风格描述，拼到 assistant 文本前。
    EMOTION_STYLE_MAP = {
        "neutral":   "natural bright clear",
        "happy":     "happy bright lively",
        "sad":       "sad gentle natural",
        "excited":   "happy excited lively",
        "shy":       "gentle cute slightly hesitant",
        "thinking":  "calm natural slightly hesitant",
        "empathy":   "gentle warm natural",
        "love":      "cute affectionate warm",
        "angry":     "angry restrained firm",
        "surprised": "surprised bright",
        "confused":  "confused natural slightly hesitant",
    }

    def __init__(self, api_key: str = None, voice: str = None):
        """
        Args:
            api_key: MiMo API Key，为 None 时从环境变量读取
            voice: 音色选择；默认从 MIMO_VOICE 读取，否则使用 mimo_default
        """
        self.api_key = api_key or os.getenv("MIMO_API_KEY", "")
        self.voice = voice or os.getenv("MIMO_VOICE", "mimo_default")
        self.model = os.getenv("MIMO_TTS_MODEL", self.MODEL)

        if not self.api_key:
            print("[TTS] 警告: MIMO_API_KEY 未设置，TTS 功能不可用")

    def _clean_text(self, text: str) -> str:
        """轻量清洗文本，保留语义和停顿，仅折叠多余空白。"""
        return re.sub(r"\s+", " ", text).strip()

    def _build_style_prefix(self, emotion: str) -> tuple[str, str]:
        """根据情感标签构建 MiMo 官方推荐的 style 前缀。"""
        style_desc = self.EMOTION_STYLE_MAP.get(emotion, self.EMOTION_STYLE_MAP["neutral"])
        return style_desc, f"({style_desc})"

    async def synthesize(
        self,
        text: str,
        emotion: str = "neutral",
        audio_format: str = "wav",
    ) -> str | None:
        """
        将文本合成为语音。

        Args:
            text: 要合成的文本（纯台词，不含风格描述）
            emotion: 情感标签（happy/sad/excited 等）
            audio_format: 输出格式 wav/mp3/pcm

        Returns:
            base64 编码的音频数据，失败返回 None
        """
        if not self.api_key:
            print("[TTS] API Key 未设置，跳过语音合成")
            return None

        if not text or not text.strip():
            return None

        cleaned_text = self._clean_text(text)
        if not cleaned_text:
            return None

        style_desc, style_prefix = self._build_style_prefix(emotion)
        styled_text = f"{style_prefix}{cleaned_text}"

        # 官方推荐：待合成文本必须放在 assistant role 中，
        # 风格控制使用 MiMo-V2.5-TTS 支持的括号标签。
        messages = [{
            "role": "assistant",
            "content": styled_text,
        }]

        payload = {
            "model": self.model,
            "messages": messages,
            "audio": {
                "format": audio_format,
                "voice": self.voice,
            },
            "max_completion_tokens": 8192,
            "temperature": 0.3,
            "top_p": 0.9,
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    self.API_URL,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status != 200:
                        error_text = await resp.text()
                        print(f"[TTS] API 错误 {resp.status}: {error_text[:200]}")
                        return None

                    data = await resp.json()

                    # 提取音频数据
                    choices = data.get("choices", [])
                    if not choices:
                        print("[TTS] API 返回空 choices")
                        return None

                    message = choices[0].get("message", {})
                    audio_obj = message.get("audio")
                    if not audio_obj:
                        print("[TTS] API 返回无 audio 数据")
                        print(f"[TTS] message keys: {list(message.keys())}")
                        return None

                    audio_b64 = audio_obj.get("data", "")
                    if not audio_b64:
                        print("[TTS] audio.data 为空")
                        return None

                    print(f"[TTS] 合成成功: {len(cleaned_text)}字, "
                          f"voice={self.voice}, "
                          f"emotion={emotion}, "
                          f"style={style_desc}, "
                          f"audio_size={len(audio_b64)}字符(base64)")
                    return audio_b64

        except asyncio.TimeoutError:
            print("[TTS] API 请求超时（30秒）")
            return None
        except aiohttp.ClientError as e:
            print(f"[TTS] 网络错误: {e}")
            return None
        except Exception as e:
            print(f"[TTS] 未知错误: {e}")
            import traceback
            traceback.print_exc()
            return None
