"""进程内事件总线：把文档状态变化推给 SSE 订阅者。

设计要点：
- 按 kb_id 分频道，前端按知识库订阅一个连接即可收到该库所有文档的事件。
- 用 asyncio.Queue 做解耦：发布方（后台解析任务）不阻塞，订阅方各自消费。
- 订阅者断开时必须清理，否则队列会一直堆积导致内存泄漏。

局限：只在单进程内有效。多 worker 部署时需要换成 Redis Pub/Sub。
"""
import asyncio
import logging
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

logger = logging.getLogger(__name__)

# kb_id -> 该知识库的所有订阅队列
_subscribers: dict[int, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)


def publish(kb_id: int, event: dict[str, Any]) -> None:
    """向指定知识库的所有订阅者广播事件。

    非阻塞：队列满时丢弃该订阅者的事件，避免拖慢后台解析任务。
    """
    queues = _subscribers.get(kb_id)
    if not queues:
        return

    for queue in list(queues):
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            # 订阅者消费太慢：丢弃本次事件，前端会靠降级轮询补齐
            logger.warning("知识库 %s 的订阅队列已满，丢弃事件", kb_id)


@asynccontextmanager
async def subscribe(kb_id: int) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
    """订阅某个知识库的事件，退出上下文时自动取消订阅。"""
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
    _subscribers[kb_id].add(queue)
    try:
        yield queue
    finally:
        _subscribers[kb_id].discard(queue)
        if not _subscribers[kb_id]:
            _subscribers.pop(kb_id, None)


def subscriber_count(kb_id: int) -> int:
    """当前订阅者数量，主要用于排查问题和测试。"""
    return len(_subscribers.get(kb_id, ()))
