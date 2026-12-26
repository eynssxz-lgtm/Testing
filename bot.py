import logging
import os
import sqlite3
import asyncio
import json
import random
import re
from io import BytesIO
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("order-bot")

def _resolve_database_path(configured_path: str | None) -> Path:
    path = Path(configured_path or "data/orders.sqlite3").expanduser()
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    return path


DATABASE_PATH = _resolve_database_path(os.getenv("DATABASE_PATH"))
ORDER_EMOJI = "<a:013Pink_Cupcake:1562794331364925453>"
COMPLETE_EMOJI = "<a:038:1564587245464330270>"
HEARTS_EMOJI = "<a:hearts7:1562814717481844808>"
PH_TIMEZONE = ZoneInfo("Asia/Manila")


class OrderDatabase:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    order_channel_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS vouch_settings (
                    guild_id INTEGER PRIMARY KEY,
                    vouch_channel_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS vouch_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    buyer_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS voided_settings (
                    guild_id INTEGER PRIMARY KEY,
                    voided_role_id INTEGER
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS voided_channel_settings (
                    guild_id INTEGER PRIMARY KEY,
                    channel_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tip_channel_settings (
                    guild_id INTEGER PRIMARY KEY,
                    channel_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sticky_messages (
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER PRIMARY KEY,
                    content TEXT NOT NULL,
                    message_id INTEGER
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS autoresponders (
                    guild_id INTEGER NOT NULL,
                    trigger TEXT NOT NULL,
                    response_text TEXT,
                    image_url TEXT,
                    PRIMARY KEY (guild_id, trigger)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    message_id INTEGER,
                    status TEXT NOT NULL,
                    buyer_id INTEGER,
                    item TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    mop TEXT NOT NULL,
                    submitted_channel_id INTEGER,
                    submitted_channel_name TEXT NOT NULL
                )
                """
            )
            order_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(orders)")
            }
            if "buyer_id" not in order_columns:
                connection.execute("ALTER TABLE orders ADD COLUMN buyer_id INTEGER")
            if "supported_by_id" not in order_columns:
                connection.execute("ALTER TABLE orders ADD COLUMN supported_by_id INTEGER")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS voided_orders (
                    order_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    buyer_id INTEGER NOT NULL,
                    role_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS giveaways (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER,
                    prize TEXT NOT NULL,
                    host_id INTEGER NOT NULL,
                    end_timestamp INTEGER NOT NULL,
                    winner_count INTEGER NOT NULL,
                    requirement_role_ids TEXT NOT NULL,
                    image_url TEXT,
                    ended INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS giveaway_entries (
                    giveaway_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (giveaway_id, user_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS giveaway_winners (
                    giveaway_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (giveaway_id, user_id)
                )
                """
            )

    def set_order_channel(self, guild_id: int, channel_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO guild_settings (guild_id, order_channel_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    order_channel_id = excluded.order_channel_id
                """,
                (guild_id, channel_id),
            )

    def get_order_channel(self, guild_id: int) -> int | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT order_channel_id FROM guild_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return int(row["order_channel_id"]) if row else None

    def set_vouch_channel(self, guild_id: int, channel_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO vouch_settings (guild_id, vouch_channel_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET vouch_channel_id = excluded.vouch_channel_id
                """,
                (guild_id, channel_id),
            )

    def get_vouch_channel(self, guild_id: int) -> int | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT vouch_channel_id FROM vouch_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return int(row["vouch_channel_id"]) if row and row["vouch_channel_id"] else None

    def save_vouch_message(
        self,
        guild_id: int,
        buyer_id: int,
        channel_id: int,
        message_id: int,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO vouch_messages (guild_id, buyer_id, channel_id, message_id)
                VALUES (?, ?, ?, ?)
                """,
                (guild_id, buyer_id, channel_id, message_id),
            )

    def get_vouch_link(self, guild_id: int, buyer_id: int) -> str | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT channel_id, message_id
                FROM vouch_messages
                WHERE guild_id = ? AND buyer_id = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (guild_id, buyer_id),
            ).fetchone()
        if row is None:
            return None
        return (
            f"https://discord.com/channels/{guild_id}/"
            f"{int(row['channel_id'])}/{int(row['message_id'])}"
        )

    def get_completed_order_guild_ids(self) -> list[int]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT DISTINCT guild_id FROM orders WHERE status = 'complete'"
            ).fetchall()
        return [int(row["guild_id"]) for row in rows]

    def set_voided_role(self, guild_id: int, role_id: int | None) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO voided_settings (guild_id, voided_role_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    voided_role_id = excluded.voided_role_id
                """,
                (guild_id, role_id),
            )

    def get_voided_role(self, guild_id: int) -> int | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT voided_role_id FROM voided_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return int(row["voided_role_id"]) if row and row["voided_role_id"] else None

    def set_voided_channel(self, guild_id: int, channel_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO voided_channel_settings (guild_id, channel_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    channel_id = excluded.channel_id
                """,
                (guild_id, channel_id),
            )

    def get_voided_channel(self, guild_id: int) -> int | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT channel_id FROM voided_channel_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return int(row["channel_id"]) if row else None

    def set_tip_channel(self, guild_id: int, channel_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO tip_channel_settings (guild_id, channel_id)
                VALUES (?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    channel_id = excluded.channel_id
                """,
                (guild_id, channel_id),
            )

    def get_tip_channel(self, guild_id: int) -> int | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT channel_id FROM tip_channel_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        return int(row["channel_id"]) if row else None

    def set_sticky(
        self,
        guild_id: int,
        channel_id: int,
        content: str,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO sticky_messages (
                    guild_id, channel_id, content, message_id
                )
                VALUES (?, ?, ?, NULL)
                ON CONFLICT(channel_id) DO UPDATE SET
                    guild_id = excluded.guild_id,
                    content = excluded.content,
                    message_id = NULL
                """,
                (guild_id, channel_id, content),
            )

    def set_sticky_message_id(self, channel_id: int, message_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE sticky_messages SET message_id = ? WHERE channel_id = ?",
                (message_id, channel_id),
            )

    def get_sticky(self, channel_id: int) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT guild_id, channel_id, content, message_id
                FROM sticky_messages
                WHERE channel_id = ?
                """,
                (channel_id,),
            ).fetchone()

    def get_sticky_messages(self) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT guild_id, channel_id, content, message_id
                FROM sticky_messages
                """
            ).fetchall()

    def clear_sticky(self, channel_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "DELETE FROM sticky_messages WHERE channel_id = ?",
                (channel_id,),
            )

    def add_autoresponder(
        self,
        guild_id: int,
        trigger: str,
        response_text: str | None,
        image_url: str | None,
    ) -> None:
        with self.connect() as connection:
            existing = connection.execute(
                """
                SELECT trigger
                FROM autoresponders
                WHERE guild_id = ? AND lower(trim(trigger)) = lower(trim(?))
                """,
                (guild_id, trigger),
            ).fetchone()
            if existing is not None:
                connection.execute(
                    """
                    UPDATE autoresponders
                    SET trigger = ?, response_text = ?, image_url = ?
                    WHERE guild_id = ? AND lower(trim(trigger)) = lower(trim(?))
                    """,
                    (trigger.strip(), response_text, image_url, guild_id, trigger),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO autoresponders (
                        guild_id, trigger, response_text, image_url
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (guild_id, trigger.strip(), response_text, image_url),
                )

    def set_autoresponder(
        self,
        guild_id: int,
        trigger: str,
        response_text: str | None,
        image_url: str | None,
    ) -> None:
        self.add_autoresponder(guild_id, trigger, response_text, image_url)

    def edit_autoresponder(
        self,
        guild_id: int,
        trigger: str,
        response_text: str | None = None,
        image_url: str | None = None,
    ) -> bool:
        with self.connect() as connection:
            existing = connection.execute(
                """
                SELECT response_text, image_url
                FROM autoresponders
                WHERE guild_id = ? AND lower(trim(trigger)) = lower(trim(?))
                """,
                (guild_id, trigger),
            ).fetchone()
            if existing is None:
                return False
            updated_text = (
                existing["response_text"]
                if response_text is None
                else response_text
            )
            updated_image = (
                existing["image_url"]
                if image_url is None
                else image_url
            )
            connection.execute(
                """
                UPDATE autoresponders
                SET response_text = ?, image_url = ?
                WHERE guild_id = ? AND lower(trim(trigger)) = lower(trim(?))
                """,
                (updated_text, updated_image, guild_id, trigger),
            )
        return True

    def get_autoresponder(
        self,
        guild_id: int,
        trigger: str,
    ) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT guild_id, trigger, response_text, image_url
                FROM autoresponders
                WHERE guild_id = ? AND lower(trim(trigger)) = lower(trim(?))
                """,
                (guild_id, trigger),
            ).fetchone()

    def get_autoresponders(self, guild_id: int) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT guild_id, trigger, response_text, image_url
                FROM autoresponders
                WHERE guild_id = ?
                ORDER BY lower(trigger), trigger
                """,
                (guild_id,),
            ).fetchall()

    def remove_autoresponder(self, guild_id: int, trigger: str) -> bool:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM autoresponders
                WHERE guild_id = ? AND lower(trim(trigger)) = lower(trim(?))
                """,
                (guild_id, trigger),
            )
        return cursor.rowcount > 0

    def create_order(
        self,
        guild_id: int,
        buyer_id: int | None,
        supported_by_id: int,
        item: str,
        quantity: int,
        mop: str,
        submitted_channel_id: int | None,
        submitted_channel_name: str,
    ) -> int:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO orders (
                    guild_id, status, buyer_id, supported_by_id, item, quantity, mop,
                    submitted_channel_id, submitted_channel_name
                )
                VALUES (?, 'processing', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    buyer_id,
                    supported_by_id,
                    item,
                    quantity,
                    mop,
                    submitted_channel_id,
                    submitted_channel_name,
                ),
            )
            return int(cursor.lastrowid)

    def set_message_id(self, order_id: int, message_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE orders SET message_id = ? WHERE id = ?",
                (message_id, order_id),
            )

    def delete_order(self, order_id: int) -> None:
        with self.connect() as connection:
            connection.execute("DELETE FROM orders WHERE id = ?", (order_id,))

    def update_status(
        self,
        order_id: int,
        status: str,
        supported_by_id: int | None = None,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE orders SET status = ? WHERE id = ?",
                (status, order_id),
            )
            if supported_by_id is not None:
                connection.execute(
                    "UPDATE orders SET supported_by_id = ? WHERE id = ?",
                    (supported_by_id, order_id),
                )

    def get_orders_with_messages(self) -> list[sqlite3.Row]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, guild_id, message_id, status, buyer_id, supported_by_id,
                       item, quantity, mop, submitted_channel_id, submitted_channel_name
                FROM orders
                WHERE message_id IS NOT NULL
                """
            ).fetchall()
        return rows

    def get_latest_order_for_channel(
        self,
        guild_id: int,
        channel_id: int,
    ) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT id, status, buyer_id, item, quantity, mop
                FROM orders
                WHERE guild_id = ?
                  AND submitted_channel_id = ?
                  AND message_id IS NOT NULL
                ORDER BY id DESC
                LIMIT 1
                """,
                (guild_id, channel_id),
            ).fetchone()

    def set_voided_order(
        self,
        guild_id: int,
        order_id: int,
        buyer_id: int,
        role_id: int,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO voided_orders (order_id, guild_id, buyer_id, role_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    guild_id = excluded.guild_id,
                    buyer_id = excluded.buyer_id,
                    role_id = excluded.role_id
                """,
                (order_id, guild_id, buyer_id, role_id),
            )

    def get_pending_void_order(
        self,
        guild_id: int,
        buyer_id: int,
        item: str,
    ) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT vo.order_id, vo.role_id
                FROM voided_orders AS vo
                JOIN orders AS o ON o.id = vo.order_id
                WHERE vo.guild_id = ?
                  AND vo.buyer_id = ?
                  AND lower(trim(o.item)) = lower(trim(?))
                ORDER BY vo.order_id
                LIMIT 1
                """,
                (guild_id, buyer_id, item),
            ).fetchone()

    def get_latest_pending_void_order(
        self,
        guild_id: int,
        buyer_id: int,
    ) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT vo.order_id, vo.role_id, o.item
                FROM voided_orders AS vo
                JOIN orders AS o ON o.id = vo.order_id
                WHERE vo.guild_id = ? AND vo.buyer_id = ?
                ORDER BY vo.order_id DESC
                LIMIT 1
                """,
                (guild_id, buyer_id),
            ).fetchone()

    def delete_voided_order(self, order_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "DELETE FROM voided_orders WHERE order_id = ?",
                (order_id,),
            )

    def create_giveaway(
        self,
        guild_id: int,
        channel_id: int,
        prize: str,
        host_id: int,
        end_timestamp: int,
        winner_count: int,
        requirement_role_ids: list[int],
        image_url: str | None,
    ) -> int:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO giveaways (
                    guild_id, channel_id, prize, host_id, end_timestamp,
                    winner_count, requirement_role_ids, image_url
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    channel_id,
                    prize,
                    host_id,
                    end_timestamp,
                    winner_count,
                    json.dumps(requirement_role_ids),
                    image_url,
                ),
            )
            return int(cursor.lastrowid)

    def set_giveaway_message_id(self, giveaway_id: int, message_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE giveaways SET message_id = ? WHERE id = ?",
                (message_id, giveaway_id),
            )

    def add_giveaway_entry(self, giveaway_id: int, user_id: int) -> bool:
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO giveaway_entries (giveaway_id, user_id)
                VALUES (?, ?)
                """,
                (giveaway_id, user_id),
            )
            return cursor.rowcount > 0

    def get_giveaway_entries(self, giveaway_id: int) -> list[int]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT user_id FROM giveaway_entries WHERE giveaway_id = ?",
                (giveaway_id,),
            ).fetchall()
        return [int(row["user_id"]) for row in rows]

    def add_giveaway_winners(self, giveaway_id: int, user_ids: list[int]) -> None:
        with self.connect() as connection:
            connection.executemany(
                """
                INSERT OR IGNORE INTO giveaway_winners (giveaway_id, user_id)
                VALUES (?, ?)
                """,
                [(giveaway_id, user_id) for user_id in user_ids],
            )

    def get_giveaway_winners(self, giveaway_id: int) -> list[int]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT user_id FROM giveaway_winners WHERE giveaway_id = ?",
                (giveaway_id,),
            ).fetchall()
        return [int(row["user_id"]) for row in rows]

    def mark_giveaway_ended(self, giveaway_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE giveaways SET ended = 1 WHERE id = ?",
                (giveaway_id,),
            )

    def delete_giveaway(self, giveaway_id: int) -> None:
        with self.connect() as connection:
            connection.execute(
                "DELETE FROM giveaway_entries WHERE giveaway_id = ?",
                (giveaway_id,),
            )
            connection.execute(
                "DELETE FROM giveaway_winners WHERE giveaway_id = ?",
                (giveaway_id,),
            )
            connection.execute(
                "DELETE FROM giveaways WHERE id = ?",
                (giveaway_id,),
            )

    def get_active_giveaways(self) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT * FROM giveaways
                WHERE ended = 0 AND message_id IS NOT NULL
                """
            ).fetchall()

    def get_giveaway(self, giveaway_id: int) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                "SELECT * FROM giveaways WHERE id = ?",
                (giveaway_id,),
            ).fetchone()

    def get_giveaway_by_message_id(
        self,
        guild_id: int,
        message_id: int,
    ) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT * FROM giveaways
                WHERE guild_id = ? AND message_id = ?
                """,
                (guild_id, message_id),
            ).fetchone()


database = OrderDatabase(DATABASE_PATH)


def render_order(order: dict[str, Any]) -> str:
    buyer_id = order.get("buyer_id")
    buyer = f"<@{buyer_id}>" if buyer_id is not None else "unknown"
    supported_by_id = order.get("supported_by_id")
    supported_by = (
        f"<@{supported_by_id}>" if supported_by_id is not None else "unknown"
    )
    status_labels = {
        "processing": "Processing",
        "complete": "Complete",
        "cancelled": "Cancelled",
    }
    status = status_labels.get(
        str(order.get("status", "processing")).lower(),
        "Processing",
    )
    submitted_channel_id = order.get("submitted_channel_id")
    channel = (
        f"<#{submitted_channel_id}>"
        if submitted_channel_id is not None
        else order["submitted_channel_name"]
    )
    return (
        f"-# ~~                                           {HEARTS_EMOJI}                                          ~~\n"
        "**𓎟𓎟𓎟𓎟𓎟  σrdᧉr quᧉuᧉ  𓎟𓎟𓎟𓎟𓎟**\n\n"
        f"      {channel}    **(๑ᵔ⤙ᵔ๑)**    {buyer}\n"
        "<:covwxdot:1578690594736177222>  "
        f"**꒰ ιtᧉm ꒱**       {order['item']}\n"
        "<:covwxdot:1578690594736177222>  "
        f"**꒰ quαntιty ꒱**       {order['quantity']}\n"
        "<:covwxdot:1578690594736177222>  "
        f"**꒰ pαιd vια ꒱**       {order['mop']}\n"
        "<:covwxdot:1578690594736177222>  "
        f"**꒰ stαtus ꒱**       {status}\n\n"
        f"**𓎟𓎟𓎟  hαndlᧉd  by  :  {supported_by}  𓎟𓎟𓎟**\n"
        f"-# ~~                                           {HEARTS_EMOJI}                                          ~~"
    )


def render_completed_order(order: dict[str, Any]) -> str:
    submitted_channel_id = order.get("submitted_channel_id")
    submitted_in = (
        f"<#{submitted_channel_id}>"
        if submitted_channel_id is not None
        else order["submitted_channel_name"]
    )
    status = str(order["status"]).lower()
    return (
        "_ _\n"
        "_             _ ~~                                                                           ~~\n"
        "_             _ "
        "<:dolcevita:1577428667670200480><:dolcevita:1577428592869253160>"
        "<:dolcevita:1577428633927028868><:dolcevita:1577428667670200480>"
        "<:dolcevita:1577428592869253160><:dolcevita:1577428633927028868>"
        "<:dolcevita:1577428667670200480><:dolcevita:1577428592869253160>"
        "<:dolcevita:1577428633927028868><:dolcevita:1577428667670200480>"
        "<:dolcevita:1577428592869253160><:dolcevita:1577428633927028868>"
        "<:dolcevita:1577428667670200480>\n"
        "_              _ **( <:13_eri:1562835293005025280> ) ⎯⎯   "
        f"σrdᧉr stαtus updαtᧉ**  `{status}`\n"
        f"-# _                          _ yσur σrdᧉr 𝓲s nσw {status} !\n\n"
        "<:sweet_roll:1561070919634522193>  **꒰ ιtᧉm ꒱**       "
        f"{order['item']}\n"
        "<:sweet_roll:1561070919634522193>  **꒰ quαntιty ꒱**       "
        f"{order['quantity']}\n"
        "<:sweet_roll:1561070919634522193>  **꒰ mσp ꒱**       "
        f"{order['mop']}\n"
        "<a:vitacheck:1557378165457027072>  **꒰ submιtted ιn ꒱**     "
        f"**(๑ᵔ⤙ᵔ๑)**    {submitted_in}\n"
        "\n"
        "_             _ ~~                                                                           ~~\n"
        "_             _ "
        "<:dolcevita:1577428734124752896><:dolcevita:1577428765460664471>"
        "<:dolcevita:1577428704160780380><:dolcevita:1577428734124752896>"
        "<:dolcevita:1577428765460664471><:dolcevita:1577428704160780380>"
        "<:dolcevita:1577428734124752896><:dolcevita:1577428765460664471>"
        "<:dolcevita:1577428704160780380><:dolcevita:1577428734124752896>"
        "<:dolcevita:1577428765460664471><:dolcevita:1577428704160780380>"
        "<:dolcevita:1577428734124752896>\n"
    )


def render_warranty_policy() -> str:
    return (
        "_      _ **` ֹ.˚𓎩 `  ( r__ᧉmιndᧉ__rs ) ⎯⎯   "
        "wαrrαnty pσlιcy !**\n\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      αll completed orders "
        "come wιth α 12 hours\n"
        "_                      _ wαrrαnty.\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      replαcements   wιll  "
        "only  be  provιded   for\n"
        "_                      _ verι𝘧ιed ιssues covered by wαrrαnty.\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      once  wαrrαnty  ιs  "
        "expιred,  the shop ιs  no\n"
        "_                      _ longer  responsιble  𝘧or  ιssues covered  by\n"
        "_                      _ the expιred wαrrαnty.\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      **N__O VᎧUC__H**  =  "
        "no   re𝘧und   and   ιtem   wιll\n"
        "_                      _ not    be    provιded   wιth   α   replαcement.\n"
        "_                      _ wαrrαnty wιll also be voιded.\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      type  **`/vouch`**  "
        "to vouch  [𝓭__σlce 𝒗ιt__α !]"
        "(https://discord.com/channels/1555578509743755306/1555592507784700025)\n"
        "_ _"
    )


def render_warranty_dm() -> str:
    return (
        "_ _\n"
        "_             _ ~~                                                                           ~~\n"
        "_             _ "
        "<:dolcevita:1577428734124752896><:dolcevita:1577428765460664471>"
        "<:dolcevita:1577428704160780380><:dolcevita:1577428734124752896>"
        "<:dolcevita:1577428765460664471><:dolcevita:1577428704160780380>"
        "<:dolcevita:1577428734124752896><:dolcevita:1577428765460664471>"
        "<:dolcevita:1577428704160780380><:dolcevita:1577428734124752896>"
        "<:dolcevita:1577428765460664471><:dolcevita:1577428704160780380>"
        "<:dolcevita:1577428734124752896>\n"
        "_      _ **` ֹ.˚𓎩 `  ( r__ᧉmιndᧉ__rs ) ⎯⎯   "
        "wαrrαnty αctιvαted !**\n\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      your purchαse ιs now "
        "offιcιαlly covered by\n"
        "_                      _ wαrrαnty.\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      replαcements   wιll  "
        "only  be  provιded   for\n"
        "_                      _ verι𝘧ιed  ιssues  covered  by  wαrrαnty.\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      pls  reαd  our  wαrrαnty  "
        "polιcy before\n"
        "_                      _ requestιng   αssιstαnce\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      **N__O VᎧUC__H**  =  "
        "**__NO WARRANTY__**\n"
        "**﹙<:dolcevita:1568681353640411207>﹚**      pls keep your proof of "
        "purchαse αnd wαrrαnty\n"
        "_                      _ detαιls    for   future     reference"
    )


def find_ticket_owner(
    channel: discord.TextChannel,
    excluded_user_id: int,
) -> discord.Member | None:
    candidates = [
        target
        for target, overwrite in channel.overwrites.items()
        if isinstance(target, discord.Member)
        and not target.bot
        and target.id != excluded_user_id
        and overwrite.view_channel is True
    ]
    return candidates[0] if len(candidates) == 1 else None


class WarrantyVouchButton(discord.ui.Button["WarrantyDmView"]):
    def __init__(self, guild_id: int) -> None:
        super().__init__(
            label="View Vouch",
            style=discord.ButtonStyle.secondary,
            custom_id=f"warranty:view-vouch:{guild_id}",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, WarrantyDmView):
            return
        try:
            link = database.get_vouch_link(view.guild_id, interaction.user.id)
        except sqlite3.Error:
            logger.exception(
                "Could not look up vouch for member %s in guild %s",
                interaction.user.id,
                view.guild_id,
            )
            await interaction.response.send_message(
                "I could not look up your vouch right now. Please try again later."
            )
            return

        if link is None:
            await interaction.response.send_message(
                "Your vouch has not been posted yet."
            )
            return
        await interaction.response.send_message(f"[Open your vouch]({link})")


class WarrantyDmView(discord.ui.LayoutView):
    def __init__(self, guild_id: int) -> None:
        super().__init__(timeout=None)
        container = discord.ui.Container(
            discord.ui.TextDisplay(render_warranty_dm()),
            discord.ui.ActionRow(WarrantyVouchButton(guild_id)),
        )
        self.guild_id = guild_id
        self.add_item(container)


class OrderStatusButton(discord.ui.Button["OrderView"]):
    def __init__(self, order_id: int, label: str, status: str) -> None:
        super().__init__(
            label=label,
            style=discord.ButtonStyle.secondary,
            custom_id=f"order:{order_id}:{status}",
        )
        self.status = status

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, OrderView):
            return

        if not interaction.permissions.manage_messages:
            await interaction.response.send_message(
                "You need Manage Messages permission to update order status.",
                ephemeral=True,
            )
            return

        previous_status = view.order["status"]
        order = view.order.copy()
        order["status"] = self.status
        order["supported_by_id"] = interaction.user.id
        try:
            database.update_status(view.order_id, self.status, interaction.user.id)
            view.order = order
            await interaction.response.edit_message(
                content=render_order(order),
                view=view,
            )
        except (discord.HTTPException, sqlite3.Error):
            logger.exception("Could not update order %s", view.order_id)
            if interaction.response.is_done():
                await interaction.followup.send(
                    "The order status could not be updated. Please try again.",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    "The order status could not be updated. Please try again.",
                    ephemeral=True,
                )
            return

        if self.status != "complete" or previous_status == "complete":
            return

        guild = interaction.guild
        buyer_id = view.order.get("buyer_id")
        if guild is not None and buyer_id is not None:
            try:
                role_id = database.get_voided_role(guild.id)
            except sqlite3.Error:
                logger.exception("Could not retrieve voided role for guild %s", guild.id)
                await interaction.followup.send(
                    "The order is complete, but I could not retrieve the voided role.",
                    ephemeral=True,
                )
                role_id = None

            if role_id is not None:
                role = guild.get_role(role_id)
                if role is None:
                    await interaction.followup.send(
                        "The order is complete, but the configured voided role "
                        "no longer exists. Set it again with `/voided`.",
                        ephemeral=True,
                    )
                else:
                    buyer = guild.get_member(int(buyer_id))
                    if buyer is None:
                        try:
                            buyer = await guild.fetch_member(int(buyer_id))
                        except discord.HTTPException:
                            logger.exception(
                                "Could not find buyer %s to assign voided role",
                                buyer_id,
                            )
                            await interaction.followup.send(
                                "The order is complete, but I could not find the "
                                "buyer to assign the voided role.",
                                ephemeral=True,
                            )
                    if buyer is not None:
                        try:
                            database.set_voided_order(
                                guild.id,
                                view.order_id,
                                buyer.id,
                                role.id,
                            )
                        except sqlite3.Error:
                            logger.exception(
                                "Could not track voided role for order %s",
                                view.order_id,
                            )
                            await interaction.followup.send(
                                "The order is complete, but I could not track "
                                "the voided role for later removal.",
                                ephemeral=True,
                            )
                        else:
                            try:
                                if role not in buyer.roles:
                                    await buyer.add_roles(
                                        role,
                                        reason=f"Order {view.order_id} completed",
                                    )
                            except discord.HTTPException:
                                logger.exception(
                                    "Could not assign voided role for order %s",
                                    view.order_id,
                                )
                                try:
                                    database.delete_voided_order(view.order_id)
                                except sqlite3.Error:
                                    logger.exception(
                                        "Could not remove role tracking for order %s",
                                        view.order_id,
                                    )
                                await interaction.followup.send(
                                    "The order is complete, but I could not assign "
                                    "the voided role. Check my role permissions.",
                                    ephemeral=True,
                                )

        source_channel_id = view.order.get("submitted_channel_id")
        source_channel = None
        if interaction.guild is not None and source_channel_id is not None:
            get_channel_or_thread = getattr(
                interaction.guild,
                "get_channel_or_thread",
                None,
            )
            if get_channel_or_thread is not None:
                source_channel = get_channel_or_thread(source_channel_id)
            else:
                source_channel = interaction.guild.get_channel(source_channel_id)

        if isinstance(source_channel, (discord.TextChannel, discord.Thread)):
            try:
                await source_channel.edit(name="done-pls-vouch")
            except discord.HTTPException:
                logger.exception(
                    "Could not rename completed order source channel %s",
                    source_channel_id,
                )
                await interaction.followup.send(
                    "The order is complete, but I could not rename the channel "
                    "to `done-pls-vouch`. Check the bot's channel permissions.",
                    ephemeral=True,
                )

            try:
                await source_channel.send(
                    content=render_completed_order(order),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                await source_channel.send(
                    content=render_warranty_policy(),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                logger.exception(
                    "Could not send the completion or warranty notice to source channel "
                    "%s for order %s",
                    source_channel_id,
                    view.order_id,
                )
                await interaction.followup.send(
                    "The order is complete, but I could not post the completion "
                    "and warranty notice in the channel where `/order` was used.",
                    ephemeral=True,
                )

class OrderView(discord.ui.View):
    def __init__(self, order_id: int, order: dict[str, Any]) -> None:
        super().__init__(timeout=None)
        self.order_id = order_id
        self.order = order
        self.add_item(OrderStatusButton(order_id, "Processing", "processing"))
        self.add_item(OrderStatusButton(order_id, "Complete", "complete"))
        self.add_item(OrderStatusButton(order_id, "Cancel", "cancelled"))


@app_commands.command(name="order", description="Post an order to the configured channel")
@app_commands.guild_only()
@app_commands.describe(
    buyer="The buyer for this order",
    item="The item being ordered",
    quantity="How many items were ordered",
    mop="The method of payment",
)
async def send_order(
    interaction: discord.Interaction,
    buyer: discord.Member,
    item: app_commands.Range[str, 1, 100],
    quantity: app_commands.Range[int, 1],
    mop: app_commands.Range[str, 1, 100],
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return

    order_channel_id = database.get_order_channel(guild.id)
    if order_channel_id is None:
        await interaction.response.send_message(
            "No order channel is configured. Run `/order-channel` first.",
            ephemeral=True,
        )
        return

    channel = guild.get_channel(order_channel_id)
    if not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            "The configured order channel is unavailable. Set it again with "
            "`/order-channel`.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(guild.me) if guild.me else None
    if permissions is None or not permissions.view_channel or not permissions.send_messages:
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    submitted_channel = interaction.channel
    source_id = submitted_channel.id if submitted_channel else None
    source_name = (
        submitted_channel.mention
        if submitted_channel
        else "an unknown channel"
    )
    await interaction.response.defer(ephemeral=True)

    order_id: int | None = None
    try:
        order_id = database.create_order(
            guild.id,
            buyer.id if buyer is not None else None,
            interaction.user.id,
            item,
            quantity,
            mop,
            source_id,
            source_name,
        )
        order = {
            "status": "processing",
            "buyer_id": buyer.id if buyer is not None else None,
            "supported_by_id": interaction.user.id,
            "item": item,
            "quantity": quantity,
            "mop": mop,
            "submitted_channel_id": source_id,
            "submitted_channel_name": source_name,
        }
        message = await channel.send(
            content=render_order(order),
            view=OrderView(order_id, order),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        database.set_message_id(order_id, message.id)
    except (discord.HTTPException, sqlite3.Error):
        logger.exception("Could not post an order in guild %s", guild.id)
        if order_id is not None:
            try:
                database.delete_order(order_id)
            except sqlite3.Error:
                logger.exception("Could not remove incomplete order %s", order_id)
        await interaction.followup.send(
            "I could not post that order. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        f"Your order was posted in {channel.mention}.",
        ephemeral=True,
    )


@app_commands.command(name="queue", description="Post this ticket's order details")
@app_commands.guild_only()
async def post_queue(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    channel = interaction.channel
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "Use `/queue` in the ticket channel that contains the order.",
            ephemeral=True,
        )
        return

    ticket_channel = (
        channel if isinstance(channel, discord.TextChannel) else channel.parent
    )
    if not isinstance(ticket_channel, discord.TextChannel):
        await interaction.response.send_message(
            "I could not identify the ticket's text channel.",
            ephemeral=True,
        )
        return

    support_member = interaction.user
    if not isinstance(support_member, discord.Member):
        await interaction.response.send_message(
            "I could not identify the support member.",
            ephemeral=True,
        )
        return

    try:
        order = database.get_latest_order_for_channel(guild.id, ticket_channel.id)
    except sqlite3.Error:
        logger.exception(
            "Could not retrieve an order for channel %s",
            ticket_channel.id,
        )
        await interaction.response.send_message(
            "I could not retrieve this ticket's order. Please try again.",
            ephemeral=True,
        )
        return

    if order is None:
        await interaction.response.send_message(
            "I could not find a posted order submitted in this ticket channel.",
            ephemeral=True,
        )
        return

    buyer_id = order["buyer_id"]
    if buyer_id is None:
        buyer = find_ticket_owner(ticket_channel, support_member.id)
        if buyer is None:
            await interaction.response.send_message(
                "This order has no saved buyer, and I could not uniquely identify "
                "the ticket owner.",
                ephemeral=True,
            )
            return
        buyer_id = buyer.id
    else:
        buyer_id = int(buyer_id)

    permissions = channel.permissions_for(guild.me) if guild.me else None
    can_send = (
        permissions.send_messages_in_threads
        if isinstance(channel, discord.Thread) and permissions is not None
        else permissions.send_messages
        if permissions is not None
        else False
    )
    if permissions is None or not permissions.view_channel or not can_send:
        await interaction.response.send_message(
            "I need permission to view and send messages in this ticket channel.",
            ephemeral=True,
        )
        return

    queue_order = {
        "status": order["status"],
        "buyer_id": buyer_id,
        "supported_by_id": support_member.id,
        "item": order["item"],
        "quantity": order["quantity"],
        "mop": order["mop"],
        "submitted_channel_id": ticket_channel.id,
        "submitted_channel_name": ticket_channel.mention,
    }
    queue_message = render_order(queue_order)

    await interaction.response.defer(ephemeral=True)
    try:
        await channel.send(
            content=queue_message,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        logger.exception("Could not post a queue message in channel %s", channel.id)
        await interaction.followup.send(
            "I could not post the queue message. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        "The queue details were posted in this ticket.",
        ephemeral=True,
    )


@app_commands.command(
    name="order-channel",
    description="Set the destination channel for order posts",
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def set_order_channel(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission to configure the order channel.",
            ephemeral=True,
        )
        return

    database.set_order_channel(interaction.guild.id, channel.id)
    await interaction.response.send_message(
        f"Orders will be posted in {channel.mention}.",
        ephemeral=True,
    )


def build_vouch_container(
    buyer: discord.Member,
    item: str,
    vouched_at: datetime,
    feedback: str,
    proof_filename: str,
) -> discord.ui.Container:
    date_text = vouched_at.strftime("%B %d, %Y")
    time_text = vouched_at.strftime("%I:%M %p PHT").lstrip("0")
    return discord.ui.Container(
        discord.ui.TextDisplay(
            "<:covwxdot:1578690594736177222><:covwxdot:1578690594736177222>"
            "<:covwxdot:1578690594736177222><:covwxdot:1578690594736177222>"
            "<:covwxdot:1578690594736177222><:covwxdot:1578690594736177222>"
            "<a:ribbon2:1562814751325556967><:covwxdot:1578690594736177222>"
            "<:covwxdot:1578690594736177222><:covwxdot:1578690594736177222>"
            "<:covwxdot:1578690594736177222><:covwxdot:1578690594736177222>"
            "<:covwxdot:1578690594736177222>\n"
            "_ _               **𓈒 ৎ  ֹ  𝓞rder  𝓓etaιℓs ◞𓏼 ˚**\n"
            "~~                                                                          ~~\n"
            "<:dolcevita:1567562829001658428><:dolcevita:1577432241074872504>"
            "<:dolcevita:1567562877156593714><:dolcevita:1567562829001658428>"
            "<:dolcevita:1577432241074872504><:dolcevita:1567562877156593714>"
            "<:dolcevita:1567562829001658428><:dolcevita:1577432241074872504>"
            "<:dolcevita:1567562877156593714><:dolcevita:1567562829001658428>"
            "<:dolcevita:1577432241074872504><:dolcevita:1567562877156593714>"
            "<:dolcevita:1567562829001658428>\n"
            f"**๑ ꒰ buyᧉr ꒱**  :  {buyer.mention}\n"
            "~~                                                                          ~~\n"
            f"**꒰ ιtᧉm ꒱**       {item}\n"
            f"**꒰ datᧉ vσuchᧉd ꒱**       {date_text}\n"
            f"**꒰ timᧉ vσuchᧉd ꒱**       {time_text}\n"
            f"**꒰ fᧉᧉdback  ꒱**       {feedback}\n"
            "**꒰ prσσf ꒱**     "
        ),
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(media=f"attachment://{proof_filename}")
        ),
        discord.ui.TextDisplay(
            "~~                                                                          ~~\n"
            "<:dolcevita:1567562829001658428><:dolcevita:1577432241074872504>"
            "<:dolcevita:1567562877156593714><:dolcevita:1567562829001658428>"
            "<:dolcevita:1577432241074872504><:dolcevita:1567562877156593714>"
            "<:dolcevita:1567562829001658428><:dolcevita:1577432241074872504>"
            "<:dolcevita:1567562877156593714><:dolcevita:1567562829001658428>"
            "<:dolcevita:1577432241074872504><:dolcevita:1567562877156593714>"
            "<:dolcevita:1567562829001658428>"
        ),
    )


def build_vouch_view(
    buyer: discord.Member,
    item: str,
    vouched_at: datetime,
    feedback: str,
    proof_filename: str,
) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView()
    view.add_item(
        build_vouch_container(buyer, item, vouched_at, feedback, proof_filename)
    )
    return view


class VouchConfirmationButton(
    discord.ui.Button["VouchConfirmationView"]
):
    def __init__(
        self,
        label: str,
        style: discord.ButtonStyle,
        confirm: bool,
    ) -> None:
        super().__init__(label=label, style=style)
        self.confirm = confirm

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.view is not None:
            await self.view.handle_button(interaction, self.confirm)


class VouchConfirmationView(discord.ui.LayoutView):
    def __init__(
        self,
        requester_id: int,
        channel: discord.TextChannel,
        source_channel: discord.TextChannel | discord.Thread,
        buyer: discord.Member,
        item: str,
        vouched_at: datetime,
        feedback: str,
        proof_filename: str,
        proof_data: bytes,
    ) -> None:
        super().__init__(timeout=300)
        self.requester_id = requester_id
        self.channel = channel
        self.source_channel = source_channel
        self.buyer = buyer
        self.item = item
        self.vouched_at = vouched_at
        self.feedback = feedback
        self.proof_filename = proof_filename
        self.proof_data = proof_data
        self.finished = False
        self.sending = False
        self.preview_message: discord.InteractionMessage | None = None
        self.container = build_vouch_container(
            buyer,
            item,
            vouched_at,
            feedback,
            proof_filename,
        )
        self.buttons = discord.ui.ActionRow(
            VouchConfirmationButton(
                "Confirm send it",
                discord.ButtonStyle.success,
                confirm=True,
            ),
            VouchConfirmationButton(
                "cancel",
                discord.ButtonStyle.secondary,
                confirm=False,
            ),
        )
        self.container.add_item(self.buttons)
        self.add_item(self.container)

    def set_buttons_disabled(self, disabled: bool) -> None:
        for button in self.buttons.children:
            button.disabled = disabled

    def add_status(self, message: str) -> None:
        self.container.add_item(discord.ui.Separator())
        self.container.add_item(discord.ui.TextDisplay(message))

    async def post_vouch_to_channel(
        self,
        channel: discord.TextChannel | discord.Thread,
    ) -> discord.Message:
        return await channel.send(
            view=build_vouch_view(
                self.buyer,
                self.item,
                self.vouched_at,
                self.feedback,
                self.proof_filename,
            ),
            file=discord.File(
                BytesIO(self.proof_data),
                filename=self.proof_filename,
            ),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def post_confirmed_vouch(
        self,
    ) -> tuple[discord.Message, bool]:
        vouch_message = await self.post_vouch_to_channel(self.channel)
        if self.source_channel.id == self.channel.id:
            return vouch_message, True

        try:
            await self.post_vouch_to_channel(self.source_channel)
        except discord.HTTPException:
            logger.exception(
                "Vouch was posted to archive channel %s but not source channel %s",
                self.channel.id,
                self.source_channel.id,
            )
            return vouch_message, False
        return vouch_message, True

    async def clear_voided_role_after_vouch(
        self,
        interaction: discord.Interaction,
    ) -> None:
        guild = self.channel.guild
        try:
            pending_order = database.get_pending_void_order(
                guild.id,
                self.buyer.id,
                self.item,
            )
            if pending_order is None:
                return

            order_id = int(pending_order["order_id"])
            role = guild.get_role(int(pending_order["role_id"]))
            if role is not None and role in self.buyer.roles:
                await self.buyer.remove_roles(
                    role,
                    reason=f"Order {order_id} was vouched",
                )

            database.delete_voided_order(order_id)
        except (discord.HTTPException, sqlite3.Error):
            logger.exception(
                "Vouch posted, but could not clear the voided role for member %s",
                self.buyer.id,
            )
            await interaction.followup.send(
                "The vouch was posted, but I could not clear the voided role. "
                "Please check the bot's role permissions.",
                ephemeral=True,
            )

    async def handle_button(
        self,
        interaction: discord.Interaction,
        confirm: bool,
    ) -> None:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Only the person who ran `/vouch` can confirm or cancel it.",
                ephemeral=True,
            )
            return

        if self.finished or self.sending:
            await interaction.response.send_message(
                "This vouch confirmation is no longer active.",
                ephemeral=True,
            )
            return

        if not confirm:
            self.finished = True
            self.set_buttons_disabled(True)
            self.add_status("Cancelled. Nothing was posted.")
            await interaction.response.edit_message(view=self)
            return

        self.sending = True
        self.set_buttons_disabled(True)
        await interaction.response.edit_message(view=self)

        try:
            vouch_message, source_vouch_posted = await self.post_confirmed_vouch()
        except discord.HTTPException:
            logger.exception(
                "Could not post a vouch in guild %s",
                self.channel.guild.id,
            )
            self.sending = False
            self.set_buttons_disabled(False)
            try:
                await interaction.message.edit(view=self)
            except discord.HTTPException:
                logger.exception("Could not restore a vouch confirmation")
            await interaction.followup.send(
                "I could not post that vouch. Check my channel permissions and try again.",
                ephemeral=True,
            )
            return

        try:
            database.save_vouch_message(
                self.channel.guild.id,
                self.buyer.id,
                vouch_message.channel.id,
                vouch_message.id,
            )
        except sqlite3.Error:
            logger.exception(
                "Vouch was posted but could not be saved for member %s in guild %s",
                self.buyer.id,
                self.channel.guild.id,
            )
            await interaction.followup.send(
                "Your vouch was posted, but I could not save its link for the "
                "warranty DM button.",
                ephemeral=True,
            )

        try:
            guild_id = self.channel.guild.id
            warranty_view = WarrantyDmView(guild_id)
            interaction.client.add_view(warranty_view)
            await self.buyer.send(
                view=warranty_view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            logger.exception(
                "Could not send warranty activation DM to buyer %s after vouch",
                self.buyer.id,
            )
            await interaction.followup.send(
                "The vouch was posted, but I could not DM you the warranty activation.",
                ephemeral=True,
            )

        await self.clear_voided_role_after_vouch(interaction)
        self.finished = True
        self.sending = False
        status = f"Vouch posted in {self.channel.mention}."
        if not source_vouch_posted:
            status += (
                f" I could not also post it in {self.source_channel.mention}."
            )
            await interaction.followup.send(
                f"The vouch was posted in {self.channel.mention}, but I could "
                f"not also post it in {self.source_channel.mention}. Check my "
                "channel permissions.",
                ephemeral=True,
            )
        self.add_status(status)
        try:
            await interaction.message.edit(view=self)
        except discord.HTTPException:
            logger.exception("Could not update a completed vouch confirmation")
            await interaction.followup.send(
                f"Your vouch was posted in {self.channel.mention}, but I could "
                "not update this preview.",
                ephemeral=True,
            )

    async def on_timeout(self) -> None:
        if self.finished or self.sending:
            return

        self.finished = True
        self.set_buttons_disabled(True)
        self.add_status("This confirmation expired. Nothing was sent.")
        if self.preview_message is not None:
            try:
                await self.preview_message.edit(view=self)
            except discord.HTTPException:
                logger.exception("Could not update an expired vouch confirmation")


@app_commands.command(name="vouch", description="Post a customer vouch")
@app_commands.guild_only()
@app_commands.describe(
    item="The item purchased",
    feedback="The customer's feedback",
    proof="An image showing the vouch or proof",
)
async def send_vouch(
    interaction: discord.Interaction,
    item: app_commands.Range[str, 1, 100],
    feedback: app_commands.Range[str, 1, 500],
    proof: discord.Attachment,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            "I could not identify the member who ran `/vouch`.",
            ephemeral=True,
        )
        return
    buyer = interaction.user
    source_channel = interaction.channel
    if not isinstance(source_channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "I can only post a vouch from a text channel or thread.",
            ephemeral=True,
        )
        return

    if not proof.content_type or not proof.content_type.startswith("image/"):
        await interaction.response.send_message(
            "Proof must be an image attachment.",
            ephemeral=True,
        )
        return

    vouch_channel_id = database.get_vouch_channel(guild.id)
    if vouch_channel_id is None:
        await interaction.response.send_message(
            "No vouch channel is configured. Run `/vouch-channel` first.",
            ephemeral=True,
        )
        return

    channel = guild.get_channel(vouch_channel_id)
    if not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            "The configured vouch channel is unavailable. Set it again with "
            "`/vouch-channel`.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(guild.me) if guild.me else None
    if (
        permissions is None
        or not permissions.view_channel
        or not permissions.send_messages
        or not permissions.attach_files
    ):
        await interaction.response.send_message(
            f"I need permission to view, send messages, and attach files in "
            f"{channel.mention}.",
            ephemeral=True,
        )
        return

    if source_channel.id != channel.id:
        source_permissions = (
            source_channel.permissions_for(guild.me) if guild.me else None
        )
        can_send_to_source = (
            source_permissions.send_messages_in_threads
            if isinstance(source_channel, discord.Thread)
            and source_permissions is not None
            else source_permissions.send_messages
            if source_permissions is not None
            else False
        )
        if (
            source_permissions is None
            or not source_permissions.view_channel
            or not can_send_to_source
            or not source_permissions.attach_files
        ):
            await interaction.response.send_message(
                f"I need permission to view, send messages, and attach files in "
                f"{source_channel.mention}.",
                ephemeral=True,
            )
            return

    await interaction.response.defer(ephemeral=True)
    try:
        proof_data = await proof.read()
        vouched_at = datetime.now(PH_TIMEZONE)
        view = VouchConfirmationView(
            interaction.user.id,
            channel,
            source_channel,
            buyer,
            item,
            vouched_at,
            feedback,
            proof.filename,
            proof_data,
        )
        view.preview_message = await interaction.edit_original_response(
            view=view,
            attachments=[
                discord.File(
                    BytesIO(proof_data),
                    filename=proof.filename,
                )
            ],
        )
    except discord.HTTPException:
        logger.exception("Could not prepare a vouch preview in guild %s", guild.id)
        await interaction.followup.send(
            "I could not prepare that vouch preview. Please try again.",
            ephemeral=True,
        )
        return

@app_commands.command(
    name="vouch-channel",
    description="Set the destination channel for vouch posts",
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def set_vouch_channel(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission to configure the vouch channel.",
            ephemeral=True,
        )
        return

    database.set_vouch_channel(interaction.guild.id, channel.id)
    await interaction.response.send_message(
        f"Vouches will be posted in {channel.mention}.",
        ephemeral=True,
    )


@app_commands.command(
    name="voided",
    description="Set the role buyers receive when an order is completed",
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.describe(
    role="The role to assign to buyers until they vouch for their purchase",
)
async def set_voided_role(
    interaction: discord.Interaction,
    role: discord.Role,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission to configure the voided role.",
            ephemeral=True,
        )
        return
    bot_member = guild.me
    if (
        bot_member is None
        or not bot_member.guild_permissions.manage_roles
        or role.managed
        or role >= bot_member.top_role
    ):
        await interaction.response.send_message(
            "I need Manage Roles permission, and the configured role must be "
            "below my highest role.",
            ephemeral=True,
        )
        return

    try:
        database.set_voided_role(guild.id, role.id)
    except sqlite3.Error:
        logger.exception("Could not save voided role for guild %s", guild.id)
        await interaction.response.send_message(
            "I could not save the voided role. Please try again.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Buyers will receive {role.mention} when their order is completed. "
        "The role is removed after they vouch for the item.",
        ephemeral=True,
    )


void_group = app_commands.Group(
    name="void",
    description="Send void announcements",
)


@void_group.command(
    name="channel",
    description="Set the destination for void announcements",
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.describe(
    channel="The channel where void announcements will be posted",
)
async def set_void_channel(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission to configure the void channel.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(guild.me) if guild.me else None
    if (
        permissions is None
        or not permissions.view_channel
        or not permissions.send_messages
    ):
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    try:
        database.set_voided_channel(guild.id, channel.id)
    except sqlite3.Error:
        logger.exception("Could not save void channel for guild %s", guild.id)
        await interaction.response.send_message(
            "I could not save the void channel. Please try again.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Void announcements will be sent in {channel.mention}.",
        ephemeral=True,
    )


def build_void_announcement(
    user: discord.Member,
    item: str,
    reason: str,
) -> str:
    decoration = (
        "<:dolcevita:1570241920809050204><:covwxdot:1578690594736177222>" * 6
        + "<:dolcevita:1570241920809050204>"
    )
    return (
        f"**( <:sweet_roll:1561070919634522193> )** {user.mention}, y__σur wαrrαnt__y\n"
        "_    _ hαs    bᧉᧉn     **`vσιdᧉd`**.\n"
        "~~                                                                           ~~\n"
        f"{decoration}\n"
        f"**꒰ usᧉr ꒱**       {user.mention}  ♡ \n"
        f"**꒰ ιtᧉm purchαsᧉd ꒱**       {item}\n"
        f"**꒰ rᧉαsσn ꒱**       {reason}\n"
        f"{decoration}\n"
        "~~                                                                           ~~"
    )


@void_group.command(
    name="send",
    description="Announce a user's voided warranty",
)
@app_commands.default_permissions(manage_roles=True)
@app_commands.guild_only()
@app_commands.describe(
    user="The user whose warranty was voided",
    item="The purchased item",
    reason="Why the warranty was voided",
)
async def send_void_announcement(
    interaction: discord.Interaction,
    user: discord.Member,
    item: app_commands.Range[str, 1, 100],
    reason: app_commands.Range[str, 1, 500],
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_roles:
        await interaction.response.send_message(
            "You need Manage Roles permission to send a void announcement.",
            ephemeral=True,
        )
        return
    if not reason.strip():
        await interaction.response.send_message(
            "The void reason cannot be empty.",
            ephemeral=True,
        )
        return

    try:
        channel_id = database.get_voided_channel(guild.id)
    except sqlite3.Error:
        logger.exception("Could not retrieve void channel for guild %s", guild.id)
        await interaction.response.send_message(
            "I could not retrieve the void channel. Please try again.",
            ephemeral=True,
        )
        return

    if channel_id is None:
        await interaction.response.send_message(
            "No void channel is configured. Run "
            "`/void channel channel:<channel>` first.",
            ephemeral=True,
        )
        return

    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            "The configured void channel is unavailable. Set it again with "
            "`/void channel`.",
            ephemeral=True,
        )
        return
    permissions = channel.permissions_for(guild.me) if guild.me else None
    if (
        permissions is None
        or not permissions.view_channel
        or not permissions.send_messages
    ):
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    announcement = build_void_announcement(user, item, reason)

    await interaction.response.defer(ephemeral=True)
    try:
        await channel.send(
            content=announcement,
            allowed_mentions=discord.AllowedMentions(users=[user]),
        )
    except discord.HTTPException:
        logger.exception("Could not post a void announcement in channel %s", channel.id)
        await interaction.followup.send(
            "I could not post the void announcement. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        f"The void announcement for {user.mention} was posted in {channel.mention}.",
        ephemeral=True,
    )


tip_group = app_commands.Group(
    name="tip",
    description="Configure and send tips",
)


@tip_group.command(
    name="channel",
    description="Set the destination channel for tips",
)
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
@app_commands.describe(
    channel="The channel where tips will be posted",
)
async def set_tip_channel(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission to configure the tip channel.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(guild.me) if guild.me else None
    if (
        permissions is None
        or not permissions.view_channel
        or not permissions.send_messages
    ):
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    try:
        database.set_tip_channel(guild.id, channel.id)
    except sqlite3.Error:
        logger.exception("Could not save tip channel for guild %s", guild.id)
        await interaction.response.send_message(
            "I could not save the tip channel. Please try again.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Tips will be sent in {channel.mention}.",
        ephemeral=True,
    )


@tip_group.command(
    name="send",
    description="Send a tip to the configured tip channel",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(
    amount="The tip amount",
)
async def send_tip(
    interaction: discord.Interaction,
    amount: app_commands.Range[str, 1, 100],
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to send tips.",
            ephemeral=True,
        )
        return
    if not amount.strip():
        await interaction.response.send_message(
            "The tip amount cannot be empty.",
            ephemeral=True,
        )
        return

    ticket_channel = interaction.channel
    if ticket_channel is None:
        await interaction.response.send_message(
            "I could not identify the ticket channel.",
            ephemeral=True,
        )
        return

    try:
        order = database.get_latest_order_for_channel(guild.id, ticket_channel.id)
    except sqlite3.Error:
        logger.exception("Could not retrieve an order for channel %s", ticket_channel.id)
        await interaction.response.send_message(
            "I could not retrieve this ticket's order. Please try again.",
            ephemeral=True,
        )
        return

    if order is None:
        await interaction.response.send_message(
            "I could not find a posted order in this ticket channel.",
            ephemeral=True,
        )
        return

    buyer_id = order["buyer_id"]
    if buyer_id is None:
        await interaction.response.send_message(
            "This order does not have a buyer.",
            ephemeral=True,
        )
        return

    buyer = guild.get_member(int(buyer_id))
    if buyer is None:
        try:
            buyer = await guild.fetch_member(int(buyer_id))
        except discord.HTTPException:
            buyer = None
    if buyer is None:
        await interaction.response.send_message(
            "The buyer from this order is no longer available.",
            ephemeral=True,
        )
        return

    try:
        channel_id = database.get_tip_channel(guild.id)
    except sqlite3.Error:
        logger.exception("Could not retrieve tip channel for guild %s", guild.id)
        await interaction.response.send_message(
            "I could not retrieve the tip channel. Please try again.",
            ephemeral=True,
        )
        return

    if channel_id is None:
        await interaction.response.send_message(
            "No tip channel is configured. Run `/tip channel channel:<channel>` first.",
            ephemeral=True,
        )
        return

    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            "The configured tip channel is unavailable. Set it again with "
            "`/tip channel`.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(guild.me) if guild.me else None
    if (
        permissions is None
        or not permissions.view_channel
        or not permissions.send_messages
    ):
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        tip_message = (
            "_ _ <:dolcevita:1567562931326025738>"
            "<:dolcevita:1567562829001658428>"
            "<:dolcevita:1567562931326025738>"
            "<:dolcevita:1567562829001658428>"
            "<:dolcevita:1567562931326025738>"
            "<:dolcevita:1567562829001658428>"
            "<:dolcevita:1567562931326025738>"
            "<:dolcevita:1567562829001658428>"
            "<:dolcevita:1567562931326025738>"
            "<:dolcevita:1567562829001658428>"
            "<:dolcevita:1567562931326025738>"
            "<:dolcevita:1567562829001658428>\n"
            "_ _\n"
            "_ _            ꮺ  <:00_treat:1562793410157613156>"
            "  **tip  tip  tip  !**    ࣪    ⊹\n"
            "_ _\n"
            f"_ _        {amount.strip()}   tip   from  {buyer.mention}\n"
            "_ _    thank   you   for   your   sugar  tip!\n"
            "_ _\n"
            "_ _ <:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
            "<:Bandage:1566436975416844298>"
        )
        await channel.send(
            content=tip_message,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        logger.exception("Could not post a tip in guild %s", guild.id)
        await interaction.followup.send(
            "I could not post the tip. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        f"The tip was posted in {channel.mention}.",
        ephemeral=True,
    )


@app_commands.command(
    name="say",
    description="Send a message as the bot in the current channel",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(message="The message for the bot to send")
async def say_as_bot(
    interaction: discord.Interaction,
    message: app_commands.Range[str, 1, 2000],
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to use `/say`.",
            ephemeral=True,
        )
        return

    channel = interaction.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "I can only send messages in text channels or threads.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(interaction.guild.me)
    if not permissions.view_channel or not permissions.send_messages:
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        await channel.send(
            content=message,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        logger.exception("Could not send a /say message in guild %s", interaction.guild.id)
        await interaction.followup.send(
            "I could not send that message. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.delete_original_response()


@app_commands.command(
    name="sticky",
    description="Keep a message at the bottom of the channel",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(
    message="The sticky message to keep in this channel; omit to clear it",
)
async def set_sticky(
    interaction: discord.Interaction,
    message: str | None = None,
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to use `/sticky`.",
            ephemeral=True,
        )
        return

    channel = interaction.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "I can only set a sticky in text channels or threads.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(interaction.guild.me)
    if not permissions.view_channel or not permissions.send_messages:
        await interaction.response.send_message(
            f"I need permission to view and send messages in {channel.mention}.",
            ephemeral=True,
        )
        return

    if message is None:
        await interaction.response.defer(ephemeral=True)
        sticky = database.get_sticky(channel.id)
        if sticky is not None and sticky["message_id"] is not None:
            try:
                old_message = await channel.fetch_message(int(sticky["message_id"]))
                await old_message.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass
        database.clear_sticky(channel.id)
        await interaction.delete_original_response()
        return

    if not message.strip():
        await interaction.response.send_message(
            "The sticky message cannot be empty.",
            ephemeral=True,
        )
        return
    if len(message) > 2000:
        await interaction.response.send_message(
            "The sticky message cannot exceed 2000 characters.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        sticky = database.get_sticky(channel.id)
        if sticky is not None and sticky["message_id"] is not None:
            try:
                old_message = await channel.fetch_message(int(sticky["message_id"]))
                await old_message.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

        database.set_sticky(interaction.guild.id, channel.id, message)
        sticky_message = await channel.send(
            content=message,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        database.set_sticky_message_id(channel.id, sticky_message.id)
    except (discord.HTTPException, sqlite3.Error):
        logger.exception("Could not set a sticky in channel %s", channel.id)
        await interaction.followup.send(
            "I could not set that sticky. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.delete_original_response()


autoresponder_group = app_commands.Group(
    name="autoresponder",
    description="Create and manage automatic responses",
)


@autoresponder_group.command(
    name="add",
    description="Add an automatic text or image response",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(
    trigger="The message that triggers the response",
    text="Optional text response",
    image="Optional image response",
)
async def add_autoresponder(
    interaction: discord.Interaction,
    trigger: app_commands.Range[str, 1, 100],
    text: app_commands.Range[str, 1, 2000] | None = None,
    image: discord.Attachment | None = None,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to use `/autoresponder`.",
            ephemeral=True,
        )
        return
    if not trigger.strip():
        await interaction.response.send_message(
            "The autoresponder trigger cannot be empty.",
            ephemeral=True,
        )
        return
    if text is None and image is None:
        await interaction.response.send_message(
            "Provide either text or an image for the autoresponder.",
            ephemeral=True,
        )
        return
    if image is not None and (
        not image.content_type or not image.content_type.startswith("image/")
    ):
        await interaction.response.send_message(
            "The autoresponder image must be an image attachment.",
            ephemeral=True,
        )
        return

    try:
        database.add_autoresponder(
            guild.id,
            trigger.strip(),
            text,
            image.url if image is not None else None,
        )
    except sqlite3.Error:
        logger.exception("Could not add autoresponder in guild %s", guild.id)
        await interaction.response.send_message(
            "I could not save that autoresponder. Please try again.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Added an autoresponder for `{trigger.strip()}`.",
        ephemeral=True,
    )


@autoresponder_group.command(
    name="edit",
    description="Edit an autoresponder's text or image",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(
    trigger="The message trigger to edit",
    text="Optional new text response",
    image="Optional new image response",
)
async def edit_autoresponder(
    interaction: discord.Interaction,
    trigger: app_commands.Range[str, 1, 100],
    text: app_commands.Range[str, 1, 2000] | None = None,
    image: discord.Attachment | None = None,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to use `/autoresponder`.",
            ephemeral=True,
        )
        return
    if text is None and image is None:
        await interaction.response.send_message(
            "Provide either new text or a new image to edit.",
            ephemeral=True,
        )
        return
    if image is not None and (
        not image.content_type or not image.content_type.startswith("image/")
    ):
        await interaction.response.send_message(
            "The autoresponder image must be an image attachment.",
            ephemeral=True,
        )
        return

    try:
        edited = database.edit_autoresponder(
            guild.id,
            trigger.strip(),
            text,
            image.url if image is not None else None,
        )
    except sqlite3.Error:
        logger.exception("Could not edit autoresponder in guild %s", guild.id)
        await interaction.response.send_message(
            "I could not update that autoresponder. Please try again.",
            ephemeral=True,
        )
        return
    if not edited:
        await interaction.response.send_message(
            f"No autoresponder was found for `{trigger.strip()}`.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Updated the autoresponder for `{trigger.strip()}`.",
        ephemeral=True,
    )


@autoresponder_group.command(
    name="remove",
    description="Remove an autoresponder",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(trigger="The message trigger to remove")
async def remove_autoresponder(
    interaction: discord.Interaction,
    trigger: app_commands.Range[str, 1, 100],
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to use `/autoresponder`.",
            ephemeral=True,
        )
        return

    try:
        removed = database.remove_autoresponder(guild.id, trigger.strip())
    except sqlite3.Error:
        logger.exception("Could not remove autoresponder in guild %s", guild.id)
        await interaction.response.send_message(
            "I could not remove that autoresponder. Please try again.",
            ephemeral=True,
        )
        return
    if not removed:
        await interaction.response.send_message(
            f"No autoresponder was found for `{trigger.strip()}`.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Removed the autoresponder for `{trigger.strip()}`.",
        ephemeral=True,
    )


giveaway_group = app_commands.Group(
    name="giveaway",
    description="Create and manage giveaways",
)


@giveaway_group.command(
    name="start",
    description="Start a giveaway",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(
    prize="The prize for the giveaway",
    host="The member hosting the giveaway",
    duration="How long the giveaway lasts, such as 10m, 2h, or 1d",
    winners="Number of winners",
    requirement_roles="Optional role names or mentions, separated by commas",
    image="Optional giveaway image",
)
async def start_giveaway(
    interaction: discord.Interaction,
    prize: app_commands.Range[str, 1, 200],
    host: discord.Member,
    duration: app_commands.Range[str, 1, 100],
    winners: app_commands.Range[int, 1, 20],
    requirement_roles: app_commands.Range[str, 1, 500] | None = None,
    image: discord.Attachment | None = None,
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to start a giveaway.",
            ephemeral=True,
        )
        return

    channel = interaction.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "I can only start giveaways in text channels or threads.",
            ephemeral=True,
        )
        return

    permissions = channel.permissions_for(interaction.guild.me)
    if (
        not permissions.view_channel
        or not permissions.send_messages
        or not permissions.embed_links
    ):
        await interaction.response.send_message(
            f"I need permission to view, send messages, and embed links in "
            f"{channel.mention}.",
            ephemeral=True,
        )
        return

    giveaway_duration = parse_giveaway_duration(duration)
    if giveaway_duration is None:
        await interaction.response.send_message(
            "Invalid duration. Use combinations such as `30m`, `2h`, `1d12h`, "
            "or `1h30m` (maximum 365 days).",
            ephemeral=True,
        )
        return

    if image is not None:
        if not image.content_type or not image.content_type.startswith("image/"):
            await interaction.response.send_message(
                "The giveaway image must be an image attachment.",
                ephemeral=True,
            )
            return

    role_ids = resolve_giveaway_roles(interaction.guild, requirement_roles)
    if requirement_roles and not role_ids:
        await interaction.response.send_message(
            "No valid giveaway roles were found. Use role names or role mentions.",
            ephemeral=True,
        )
        return

    end_timestamp = int(
        (datetime.now(PH_TIMEZONE) + giveaway_duration).timestamp()
    )
    image_url = image.url if image is not None else None
    await interaction.response.defer(ephemeral=True)

    giveaway_id: int | None = None
    try:
        giveaway_id = database.create_giveaway(
            interaction.guild.id,
            channel.id,
            prize,
            host.id,
            end_timestamp,
            int(winners),
            role_ids,
            image_url,
        )
        giveaway = database.get_giveaway(giveaway_id)
        if giveaway is None:
            raise sqlite3.Error("Giveaway row was not created")

        message = await channel.send(
            embed=build_giveaway_embed(
                prize,
                host.id,
                end_timestamp,
                int(winners),
                role_ids,
                image_url,
            ),
            view=GiveawayView(giveaway, interaction.client),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        database.set_giveaway_message_id(giveaway_id, message.id)
        giveaway = next(
            row
            for row in database.get_active_giveaways()
            if int(row["id"]) == giveaway_id
        )
        interaction.client.giveaway_tasks[giveaway_id] = asyncio.create_task(
            interaction.client.schedule_giveaway_end(
                giveaway_id,
                end_timestamp,
            )
        )
    except (discord.HTTPException, sqlite3.Error, StopIteration):
        logger.exception("Could not start giveaway in guild %s", interaction.guild.id)
        if giveaway_id is not None:
            try:
                database.delete_giveaway(giveaway_id)
            except sqlite3.Error:
                logger.exception("Could not remove incomplete giveaway %s", giveaway_id)
        await interaction.followup.send(
            "I could not start that giveaway. Check my channel permissions and try again.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        f"Giveaway started in {channel.mention}.",
        ephemeral=True,
    )


@giveaway_group.command(
    name="reroll",
    description="Reroll winners for an ended giveaway",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
@app_commands.describe(
    message_id="The message ID of the giveaway",
    winners="Number of winners to reroll",
)
async def reroll_giveaway(
    interaction: discord.Interaction,
    message_id: app_commands.Range[str, 1, 100],
    winners: app_commands.Range[int, 1, 20],
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return
    if not interaction.permissions.manage_messages:
        await interaction.response.send_message(
            "You need Manage Messages permission to reroll a giveaway.",
            ephemeral=True,
        )
        return

    if not message_id.strip().isdigit():
        await interaction.response.send_message(
            "Message ID must contain only digits.",
            ephemeral=True,
        )
        return

    giveaway_id = int(message_id)
    try:
        giveaway = database.get_giveaway_by_message_id(guild.id, giveaway_id)
    except sqlite3.Error:
        logger.exception("Could not retrieve giveaway message %s", giveaway_id)
        await interaction.response.send_message(
            "I could not retrieve that giveaway. Please try again.",
            ephemeral=True,
        )
        return

    if giveaway is None:
        await interaction.response.send_message(
            "No giveaway was found for that message ID.",
            ephemeral=True,
        )
        return
    if int(giveaway["ended"]) != 1:
        await interaction.response.send_message(
            "That giveaway has not ended yet.",
            ephemeral=True,
        )
        return

    channel = guild.get_channel(int(giveaway["channel_id"]))
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message(
            "The giveaway channel is unavailable.",
            ephemeral=True,
        )
        return

    try:
        message = await channel.fetch_message(giveaway_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        await interaction.response.send_message(
            "I could not find that giveaway message.",
            ephemeral=True,
        )
        return

    previous_winner_ids = set(
        database.get_giveaway_winners(int(giveaway["id"]))
    )
    if message.embeds:
        description = message.embeds[0].description or ""
        previous_winner_ids.update(
            int(user_id)
            for user_id in re.findall(r"<@(\d+)>", description)
        )
    database.add_giveaway_winners(
        int(giveaway["id"]),
        list(previous_winner_ids),
    )
    eligible_ids = [
        user_id
        for user_id in database.get_giveaway_entries(int(giveaway["id"]))
        if user_id not in previous_winner_ids
    ]

    reroll_count = int(winners)
    reroll_winners = (
        random.SystemRandom().sample(
            eligible_ids,
            min(reroll_count, len(eligible_ids)),
        )
        if eligible_ids
        else []
    )

    if not reroll_winners:
        await interaction.response.send_message(
            "No new eligible entries are available for reroll.",
            ephemeral=True,
        )
        return

    winner_text = ", ".join(f"<@{user_id}>" for user_id in reroll_winners)
    description = f"**Reroll Winner{'s' if len(reroll_winners) != 1 else ''}:** {winner_text}"
    allowed_mentions = discord.AllowedMentions(users=True)

    embed = discord.Embed(
        title=f"Giveaway rerolled: {giveaway['prize']}",
        description=description,
    )
    embed.add_field(
        name="Host",
        value=f"<@{int(giveaway['host_id'])}>",
        inline=True,
    )
    embed.add_field(
        name="Reroll winners",
        value=str(reroll_count),
        inline=True,
    )
    if giveaway["image_url"]:
        embed.set_image(url=giveaway["image_url"])

    try:
        await message.edit(
            embed=embed,
            allowed_mentions=allowed_mentions,
        )
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not update reroll for giveaway %s", giveaway["id"])
        await interaction.response.send_message(
            "I could not update the giveaway message.",
            ephemeral=True,
        )
        return

    try:
        database.add_giveaway_winners(int(giveaway["id"]), reroll_winners)
    except sqlite3.Error:
        logger.exception("Could not save reroll winners for giveaway %s", giveaway["id"])
        await interaction.response.send_message(
            "The reroll was posted, but I could not save its winners. "
            "Later rerolls may include previous winners.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Rerolled {len(reroll_winners)} winner(s) for the giveaway.",
        ephemeral=True,
    )


def parse_giveaway_duration(value: str) -> timedelta | None:
    compact = value.strip().lower().replace(" ", "")
    if not compact:
        return None

    matches = list(re.finditer(r"(\d+)([smhd])", compact))
    if not matches or "".join(match.group(0) for match in matches) != compact:
        return None

    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    seconds = sum(int(match.group(1)) * units[match.group(2)] for match in matches)
    if seconds <= 0 or seconds > 365 * 86400:
        return None
    return timedelta(seconds=seconds)


def resolve_giveaway_roles(
    guild: discord.Guild,
    requirement_roles: str | None,
) -> list[int]:
    if not requirement_roles or not requirement_roles.strip():
        return []

    role_ids: list[int] = []
    for raw_role in requirement_roles.split(","):
        role_text = raw_role.strip()
        if not role_text:
            continue
        match = re.fullmatch(r"<@&(\d+)>", role_text)
        if match:
            role_id = int(match.group(1))
        elif role_text.isdigit():
            role_id = int(role_text)
        else:
            role = discord.utils.get(guild.roles, name=role_text)
            role_id = role.id if role else 0
        if role_id and role_id not in role_ids:
            role_ids.append(role_id)
    return role_ids


def build_giveaway_embed(
    prize: str,
    host_id: int,
    end_timestamp: int,
    winner_count: int,
    role_ids: list[int],
    image_url: str | None = None,
    entry_count: int = 0,
) -> discord.Embed:
    requirements = (
        ", ".join(f"<@&{role_id}>" for role_id in role_ids)
        if role_ids
        else "None"
    )
    embed = discord.Embed(
        description=(
            f"Ი⑅𐑼        **Gιveαway:** {prize}\n\n"
            "Reαct or press Enter **Gιveαwαy** to pαrtιcιpαte.\n\n"
            f"<:0cpink_bow:1562803659190829126> —  Host : <@{host_id}>\n"
            f"<:0cpink_bow:1562803659190829126> —  Wιnners : {winner_count}\n"
            f"<:0cpink_bow:1562803659190829126> —  Ends : "
            f"<t:{end_timestamp}:R> (<t:{end_timestamp}:F>)\n"
            f"<:0cpink_bow:1562803659190829126> —  Requιrements : {requirements}\n"
            f"<:0cpink_bow:1562803659190829126> —  Entries : {entry_count}"
        ),
    )
    if image_url:
        embed.set_image(url=image_url)
    return embed


class GiveawayEnterButton(discord.ui.Button["GiveawayView"]):
    def __init__(self, giveaway_id: int) -> None:
        super().__init__(
            label="Enter Giveaway",
            style=discord.ButtonStyle.secondary,
            emoji="<:0cpink_bow:1562803659190829126>",
            custom_id=f"giveaway-enter:{giveaway_id}",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, GiveawayView):
            return
        if not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "You must enter this giveaway from a server.",
                ephemeral=True,
            )
            return
        if interaction.user.bot:
            await interaction.response.send_message(
                "Bots cannot enter giveaways.",
                ephemeral=True,
            )
            return

        giveaway = view.giveaway
        now = int(datetime.now().timestamp())
        if int(giveaway["end_timestamp"]) <= now or int(giveaway["ended"]) == 1:
            await interaction.response.send_message(
                "This giveaway has ended.",
                ephemeral=True,
            )
            return

        role_ids = json.loads(giveaway["requirement_role_ids"] or "[]")
        missing_role_ids = [
            role_id
            for role_id in role_ids
            if not any(role.id == role_id for role in interaction.user.roles)
        ]
        if missing_role_ids:
            required = ", ".join(f"<@&{role_id}>" for role_id in missing_role_ids)
            await interaction.response.send_message(
                f"You need this role to enter: {required}",
                ephemeral=True,
            )
            return

        entered = database.add_giveaway_entry(
            int(giveaway["id"]),
            interaction.user.id,
        )
        if interaction.message is None:
            logger.error(
                "Could not update participant count for giveaway %s: message unavailable",
                giveaway["id"],
            )
            await interaction.response.send_message(
                "Your entry was recorded, but I could not update the participant "
                "count on the giveaway message.",
                ephemeral=True,
            )
            return

        try:
            entry_count = len(database.get_giveaway_entries(int(giveaway["id"])))
            updated_embed = build_giveaway_embed(
                str(giveaway["prize"]),
                int(giveaway["host_id"]),
                int(giveaway["end_timestamp"]),
                int(giveaway["winner_count"]),
                role_ids,
                giveaway["image_url"],
                entry_count,
            )
            await interaction.message.edit(embed=updated_embed)
        except (discord.HTTPException, sqlite3.Error):
            logger.exception(
                "Could not update participant count for giveaway %s",
                giveaway["id"],
            )
            await interaction.response.send_message(
                "Your entry was recorded, but I could not update the participant "
                "count on the giveaway message.",
                ephemeral=True,
            )
            return

        if entered:
            await interaction.response.send_message(
                "You entered the giveaway!",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "You have already entered this giveaway.",
                ephemeral=True,
            )


class GiveawayView(discord.ui.View):
    def __init__(self, giveaway: sqlite3.Row, bot: "OrderBot") -> None:
        super().__init__(timeout=None)
        self.giveaway = giveaway
        self.bot = bot
        giveaway_id = int(giveaway["id"])
        self.add_item(GiveawayEnterButton(giveaway_id))


class OrderBot(commands.Bot):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.sticky_tasks: dict[int, asyncio.Task[None]] = {}
        self.giveaway_tasks: dict[int, asyncio.Task[None]] = {}

    async def end_giveaway(self, giveaway_id: int) -> None:
        giveaway = None
        for row in database.get_active_giveaways():
            if int(row["id"]) == giveaway_id:
                giveaway = row
                break
        if giveaway is None:
            return

        guild = self.get_guild(int(giveaway["guild_id"]))
        channel = guild.get_channel(int(giveaway["channel_id"])) if guild else None
        if guild is None or not isinstance(channel, (discord.TextChannel, discord.Thread)):
            database.mark_giveaway_ended(giveaway_id)
            return

        eligible_ids = database.get_giveaway_entries(giveaway_id)

        winner_count = int(giveaway["winner_count"])
        winners = (
            random.SystemRandom().sample(eligible_ids, min(winner_count, len(eligible_ids)))
            if eligible_ids
            else []
        )

        prize = giveaway["prize"]
        if winners:
            winner_text = ", ".join(f"<@{user_id}>" for user_id in winners)
            description = f"**Winner{'s' if len(winners) != 1 else ''}:** {winner_text}"
            allowed_mentions = discord.AllowedMentions(users=True)
        else:
            description = "No eligible entries were received."
            allowed_mentions = discord.AllowedMentions.none()

        embed = discord.Embed(
            title=f"Giveaway ended: {prize}",
            description=description,
        )
        embed.add_field(
            name="Host",
            value=f"<@{int(giveaway['host_id'])}>",
            inline=True,
        )
        embed.add_field(
            name="Winners requested",
            value=str(winner_count),
            inline=True,
        )
        if giveaway["image_url"]:
            embed.set_image(url=giveaway["image_url"])

        try:
            message = await channel.fetch_message(int(giveaway["message_id"]))
            await message.edit(
                embed=embed,
                view=None,
                allowed_mentions=allowed_mentions,
            )
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Could not finish giveaway %s", giveaway_id)
        else:
            try:
                database.add_giveaway_winners(giveaway_id, winners)
            except sqlite3.Error:
                logger.exception(
                    "Could not save winners for giveaway %s",
                    giveaway_id,
                )
        finally:
            database.mark_giveaway_ended(giveaway_id)

    async def schedule_giveaway_end(self, giveaway_id: int, end_timestamp: int) -> None:
        delay = max(0, end_timestamp - int(datetime.now().timestamp()))
        if delay:
            await asyncio.sleep(delay)
        await self.end_giveaway(giveaway_id)

    async def refresh_sticky(self, channel_id: int) -> None:
        sticky = database.get_sticky(channel_id)
        if sticky is None:
            return

        channel = self.get_channel(channel_id)
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            return
        if not channel.permissions_for(channel.guild.me).send_messages:
            return

        if sticky["message_id"] is not None:
            try:
                old_message = await channel.fetch_message(int(sticky["message_id"]))
                await old_message.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

        try:
            new_message = await channel.send(
                content=sticky["content"],
                allowed_mentions=discord.AllowedMentions.none(),
            )
            database.set_sticky_message_id(channel_id, new_message.id)
        except (discord.HTTPException, sqlite3.Error):
            logger.exception("Could not refresh sticky in channel %s", channel_id)

    async def schedule_sticky_refresh(self, channel_id: int) -> None:
        await asyncio.sleep(1.5)
        task = self.sticky_tasks.pop(channel_id, None)
        if task is not asyncio.current_task():
            return
        await self.refresh_sticky(channel_id)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        if message.guild is not None:
            try:
                autoresponder = database.get_autoresponder(
                    message.guild.id,
                    message.content,
                )
            except sqlite3.Error:
                logger.exception(
                    "Could not look up autoresponder in guild %s",
                    message.guild.id,
                )
                autoresponder = None

            if autoresponder is not None:
                embed = None
                if autoresponder["image_url"]:
                    embed = discord.Embed()
                    embed.set_image(url=autoresponder["image_url"])
                try:
                    await message.delete()
                except discord.HTTPException:
                    logger.exception(
                        "Could not delete autoresponder trigger message %s",
                        message.id,
                    )
                try:
                    await message.channel.send(
                        content=autoresponder["response_text"],
                        embed=embed,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.HTTPException:
                    logger.exception(
                        "Could not send autoresponder in channel %s",
                        message.channel.id,
                    )

        sticky = database.get_sticky(message.channel.id)
        if sticky is not None:
            previous_task = self.sticky_tasks.pop(message.channel.id, None)
            if previous_task is not None:
                previous_task.cancel()
            self.sticky_tasks[message.channel.id] = asyncio.create_task(
                self.schedule_sticky_refresh(message.channel.id)
            )

        await self.process_commands(message)

    async def on_ready(self) -> None:
        for sticky in database.get_sticky_messages():
            channel = self.get_channel(int(sticky["channel_id"]))
            if isinstance(channel, (discord.TextChannel, discord.Thread)):
                await self.refresh_sticky(int(sticky["channel_id"]))
        for giveaway in database.get_active_giveaways():
            giveaway_id = int(giveaway["id"])
            self.add_view(
                GiveawayView(giveaway, self),
                message_id=int(giveaway["message_id"]),
            )
            if giveaway_id not in self.giveaway_tasks:
                self.giveaway_tasks[giveaway_id] = asyncio.create_task(
                    self.schedule_giveaway_end(
                        giveaway_id,
                        int(giveaway["end_timestamp"]),
                    )
                )

    async def setup_hook(self) -> None:
        database.initialize()
        self.tree.add_command(send_order)
        self.tree.add_command(post_queue)
        self.tree.add_command(set_order_channel)
        self.tree.add_command(send_vouch)
        self.tree.add_command(set_vouch_channel)
        self.tree.add_command(set_voided_role)
        self.tree.add_command(say_as_bot)
        self.tree.add_command(set_sticky)
        self.tree.add_command(autoresponder_group)
        self.tree.add_command(giveaway_group)
        self.tree.add_command(void_group)
        self.tree.add_command(tip_group)
        await self.tree.sync()

        for row in database.get_orders_with_messages():
            order = dict(row)
            self.add_view(
                OrderView(int(order["id"]), order),
                message_id=int(order["message_id"]),
            )
        for guild_id in database.get_completed_order_guild_ids():
            self.add_view(WarrantyDmView(guild_id))


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("Set the DISCORD_TOKEN environment variable.")

    bot = OrderBot(command_prefix="!", intents=discord.Intents.default())
    bot.run(token)


if __name__ == "__main__":
    main()
