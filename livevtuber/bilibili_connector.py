"""
bilibili_connector.py — B站直播间连接器

基于 blivedm 1.1.5（GitHub dev 分支）连接 B 站直播间 WebSocket，
将 SDK 事件转换为 LiveEvent 并喂给 InputPipeline。

架构：
  blivedm.BLiveClient ──WebSocket──→ LiveEventHandler
    → web_models.XxxMessage ──→ LiveEvent ──→ InputPipeline.process()

使用方式：
    connector = BilibiliConnector(
        room_id=23567643,
        input_pipeline=pipeline,
        sessdata="xxx",  # 可选
    )
    await connector.start()   # 开始监听（非阻塞）
    await connector.stop()    # 停止监听

环境变量（.env）：
    BILI_ROOM_ID=23567643
    BILI_SESSDATA=xxx
"""

import asyncio
import http.cookies
import logging
from typing import Optional

import aiohttp
from _vendor import blivedm
from _vendor.blivedm.models import web as web_models

from input_pipeline import InputPipeline, LiveEvent, EventCategory

logger = logging.getLogger("bilibili_connector")


class LiveEventHandler(blivedm.BaseHandler):
    """将 blivedm 1.1.5 原生回调转换为 LiveEvent，投入 InputPipeline。

    所有事件类型都走原生 _on_xxx 回调，无需 raw command hack。
    """

    def __init__(self, pipeline: InputPipeline, room_id: int = 0):
        super().__init__()
        self.pipeline = pipeline
        self.room_id = room_id
        self._stats = {
            "danmaku": 0,
            "gift": 0,
            "super_chat": 0,
            "guard_buy": 0,
            "enter": 0,
            "follow": 0,
            "heartbeat": 0,
        }

    def _submit_event(self, event: LiveEvent):
        """blivedm requires sync handlers; dispatch async pipeline work explicitly."""
        asyncio.create_task(self.pipeline.process(event))

    # ================================================================
    # 心跳（人气值）
    # ================================================================

    def _on_heartbeat(self, client: blivedm.BLiveClient,
                      message: web_models.HeartbeatMessage):
        self._stats["heartbeat"] += 1
        event = LiveEvent(
            category=EventCategory.VIEWER_COUNT,
            viewer_count=message.popularity,
            raw_cmd="HEARTBEAT",
        )
        self._submit_event(event)

    # ================================================================
    # 弹幕
    # ================================================================

    def _on_danmaku(self, client: blivedm.BLiveClient,
                    message: web_models.DanmakuMessage):
        self._stats["danmaku"] += 1

        is_room_badge = (
            message.medal_room_id == self.room_id
            if message.medal_room_id and self.room_id
            else message.medal_level > 0
        )

        event = LiveEvent(
            category=EventCategory.DANMAKU,
            user_id=str(message.uid),
            user_name=message.uname,
            user_level=message.user_level,
            guard_level=message.privilege_type,
            fan_badge_level=message.medal_level,
            fan_badge_name=message.medal_name or "",
            is_room_fan_badge=is_room_badge,
            text=message.msg,
            raw_cmd="DANMU_MSG",
        )
        self._submit_event(event)

    # ================================================================
    # 礼物
    # ================================================================

    def _on_gift(self, client: blivedm.BLiveClient,
                 message: web_models.GiftMessage):
        self._stats["gift"] += 1

        if message.coin_type == "silver":
            total_rmb = 0.0
            price_per = 0.0
        else:
            total_rmb = message.total_coin / 1000.0
            price_per = total_rmb / max(1, message.num)

        event = LiveEvent(
            category=EventCategory.GIFT,
            user_id=str(message.uid),
            user_name=message.uname,
            guard_level=message.guard_level,
            gift_name=message.gift_name,
            gift_id=message.gift_id,
            gift_count=message.num,
            gift_price=price_per,
            gift_total=total_rmb,
            combo_id=message.tid or "",
            raw_cmd="SEND_GIFT",
        )
        self._submit_event(event)

    # ================================================================
    # 醒目留言（SC）
    # ================================================================

    def _on_super_chat(self, client: blivedm.BLiveClient,
                       message: web_models.SuperChatMessage):
        self._stats["super_chat"] += 1

        event = LiveEvent(
            category=EventCategory.SUPER_CHAT,
            user_id=str(message.uid),
            user_name=message.uname,
            guard_level=message.guard_level,
            text=message.message,
            sc_amount=float(message.price),
            sc_duration=message.time,
            raw_cmd="SUPER_CHAT_MESSAGE",
        )
        self._submit_event(event)

    # ================================================================
    # 上舰（USER_TOAST_MSG_V2，替代旧版 GUARD_BUY）
    # ================================================================

    def _on_user_toast_v2(self, client: blivedm.BLiveClient,
                          message: web_models.UserToastV2Message):
        # source == 2 是礼物赠送触发的 toast，不是真正上舰
        if message.source == 2:
            return

        self._stats["guard_buy"] += 1

        event = LiveEvent(
            category=EventCategory.GUARD_BUY,
            user_id=str(message.uid),
            user_name=message.username,
            guard_buy_level=message.guard_level,
            guard_buy_count=message.num,
            raw_cmd="USER_TOAST_MSG_V2",
        )
        self._submit_event(event)

    # ================================================================
    # 旧版上舰回调（GUARD_BUY，兜底）
    # ================================================================

    def _on_buy_guard(self, client: blivedm.BLiveClient,
                      message: web_models.GuardBuyMessage):
        # v2 回调会优先处理，这里只在极少数只收到旧版 GUARD_BUY 时兜底
        self._stats["guard_buy"] += 1

        event = LiveEvent(
            category=EventCategory.GUARD_BUY,
            user_id=str(message.uid),
            user_name=message.username,
            guard_buy_level=message.guard_level,
            guard_buy_count=message.num,
            raw_cmd="GUARD_BUY",
        )
        self._submit_event(event)

    # ================================================================
    # 进场 / 关注 / 分享（INTERACT_WORD_V2）
    # ================================================================

    def _on_interact_word_v2(self, client: blivedm.BLiveClient,
                             message: web_models.InteractWordV2Message):
        """msg_type: 1=进场, 2=关注, 3=分享, 4=特别关注, 5=互粉"""
        msg_type = message.msg_type

        if msg_type == 2 or msg_type == 4 or msg_type == 5:
            self._stats["follow"] += 1
            event = LiveEvent(
                category=EventCategory.FOLLOW,
                user_id=str(message.uid),
                user_name=message.username,
                raw_cmd="INTERACT_WORD_V2",
            )
        elif msg_type == 3:
            event = LiveEvent(
                category=EventCategory.SHARE,
                user_id=str(message.uid),
                user_name=message.username,
                raw_cmd="INTERACT_WORD_V2",
            )
        else:
            self._stats["enter"] += 1
            event = LiveEvent(
                category=EventCategory.ENTER,
                user_id=str(message.uid),
                user_name=message.username,
                raw_cmd="INTERACT_WORD_V2",
            )

        self._submit_event(event)

    # ================================================================
    # 舰长进场特效（ENTRY_EFFECT — 不在 blivedm 默认回调中）
    # ================================================================

    _CMD_CALLBACK_DICT = blivedm.BaseHandler._CMD_CALLBACK_DICT.copy()

    def __entry_effect_callback(self, client: blivedm.BLiveClient,
                                command: dict):
        """舰长/高能用户进场特效。ENTRY_EFFECT 是 B 站单独推送的舰长进场信号。"""
        data = command.get("data", {})
        uid = str(data.get("uid", ""))
        if not uid:
            return

        self._stats["enter"] += 1

        # 从 copy_writing 提取用户名（格式: "欢迎 <%用户名%> 进入直播间"）
        copy_writing = data.get("copy_writing", "")
        uname = ""
        if "<%" in copy_writing and "%>" in copy_writing:
            start = copy_writing.index("<%") + 2
            end = copy_writing.index("%>")
            uname = copy_writing[start:end]

        guard_level = data.get("privilege_type", 3)

        event = LiveEvent(
            category=EventCategory.ENTER_GUARD,
            user_id=uid,
            user_name=uname,
            guard_level=guard_level,
            raw_cmd="ENTRY_EFFECT",
        )
        self._submit_event(event)

    _CMD_CALLBACK_DICT["ENTRY_EFFECT"] = __entry_effect_callback

    # ================================================================
    # 统计
    # ================================================================

    def get_stats(self) -> dict:
        return self._stats.copy()


class BilibiliConnector:
    """B站直播间连接器。管理 blivedm 客户端生命周期。

    Args:
        room_id: 直播间房间号（短号/长号均可，blivedm 自动处理）
        input_pipeline: InputPipeline 实例
        sessdata: B站 cookie 中的 SESSDATA（可选）
    """

    def __init__(
        self,
        room_id: int,
        input_pipeline: InputPipeline,
        sessdata: str = "",
    ):
        self.room_id = room_id
        self.pipeline = input_pipeline
        self.sessdata = sessdata

        self._session: Optional[aiohttp.ClientSession] = None
        self._client: Optional[blivedm.BLiveClient] = None
        self._handler: Optional[LiveEventHandler] = None
        self._running = False

    async def start(self):
        """启动连接，开始监听直播间事件。"""
        if self._running:
            logger.warning("连接器已在运行中")
            return

        # 创建 aiohttp session（带 cookie）
        self._session = aiohttp.ClientSession()
        if self.sessdata:
            cookies = http.cookies.SimpleCookie()
            cookies["SESSDATA"] = self.sessdata
            cookies["SESSDATA"]["domain"] = "bilibili.com"
            self._session.cookie_jar.update_cookies(cookies)
            print(f"[BiliConnector] 已设置 SESSDATA cookie")

        # 创建 blivedm 客户端
        self._client = blivedm.BLiveClient(
            self.room_id,
            session=self._session,
        )

        # 设置事件处理器
        self._handler = LiveEventHandler(
            pipeline=self.pipeline,
            room_id=self.room_id,
        )
        self._client.set_handler(self._handler)

        # 启动（非阻塞）
        self._client.start()
        self._running = True
        print(f"[BiliConnector] 已连接直播间 {self.room_id}")
        print(f"[BiliConnector] SESSDATA: {'已配置' if self.sessdata else '未配置（用户名将打码）'}")

    async def stop(self):
        """停止监听，清理资源。"""
        if not self._running:
            return

        self._running = False

        if self._client:
            self._client.stop()
            await self._client.join()
            await self._client.stop_and_close()
            self._client = None

        if self._session:
            await self._session.close()
            self._session = None

        print(f"[BiliConnector] 已断开直播间 {self.room_id}")
        if self._handler:
            stats = self._handler.get_stats()
            print(f"[BiliConnector] 统计: "
                  f"弹幕{stats['danmaku']} 礼物{stats['gift']} "
                  f"SC{stats['super_chat']} 上舰{stats['guard_buy']} "
                  f"进场{stats['enter']} 关注{stats['follow']} "
                  f"心跳{stats['heartbeat']}")

    async def wait(self):
        """等待客户端结束（阻塞直到断开）。"""
        if self._client:
            await self._client.join()

    @property
    def is_running(self) -> bool:
        return self._running

    def get_stats(self) -> dict:
        """获取连接器统计。"""
        result = {
            "room_id": self.room_id,
            "running": self._running,
            "sessdata_configured": bool(self.sessdata),
        }
        if self._handler:
            result["events"] = self._handler.get_stats()
        return result
