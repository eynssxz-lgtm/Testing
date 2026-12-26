import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

from bot import (
    OrderDatabase,
    OrderBot,
    VouchConfirmationView,
    _resolve_database_path,
    render_order,
)


class DatabaseSettingsTests(unittest.TestCase):
    def test_confirmed_vouch_posts_to_archive_and_source_channels(self) -> None:
        archive_channel = Mock(id=1)
        source_channel = Mock(id=2)
        view = object.__new__(VouchConfirmationView)
        view.channel = archive_channel
        view.source_channel = source_channel
        view.post_vouch_to_channel = AsyncMock(return_value=Mock())

        _, source_posted = asyncio.run(view.post_confirmed_vouch())

        self.assertTrue(source_posted)
        self.assertEqual(
            view.post_vouch_to_channel.await_args_list,
            [call(archive_channel), call(source_channel)],
        )

    def test_confirmed_vouch_posts_only_once_when_channels_match(self) -> None:
        channel = Mock(id=1)
        view = object.__new__(VouchConfirmationView)
        view.channel = channel
        view.source_channel = channel
        view.post_vouch_to_channel = AsyncMock(return_value=Mock())

        _, source_posted = asyncio.run(view.post_confirmed_vouch())

        self.assertTrue(source_posted)
        view.post_vouch_to_channel.assert_awaited_once_with(channel)

    def test_matching_vouch_removes_role_with_other_pending_orders(self) -> None:
        role = object()
        buyer = Mock(roles=[role], id=42)
        buyer.remove_roles = AsyncMock()
        guild = Mock()
        guild.get_role.return_value = role
        channel = Mock(guild=guild)
        view = object.__new__(VouchConfirmationView)
        view.buyer = buyer
        view.channel = channel
        view.item = "Test item"
        interaction = Mock()

        with patch("bot.database") as mock_database:
            mock_database.get_pending_void_order.return_value = {
                "order_id": 17,
                "role_id": 5,
            }
            asyncio.run(view.clear_voided_role_after_vouch(interaction))

        buyer.remove_roles.assert_awaited_once_with(
            role,
            reason="Order 17 was vouched",
        )
        mock_database.delete_voided_order.assert_called_once_with(17)

    def test_render_order_matches_queue_card_format_and_status(self) -> None:
        rendered = render_order({
            "status": "complete",
            "buyer_id": 42,
            "supported_by_id": 7,
            "item": "Test item",
            "quantity": 2,
            "mop": "GCash",
            "submitted_channel_id": 99,
            "submitted_channel_name": "test-ticket",
        })

        self.assertIn("σrdᧉr quᧉuᧉ", rendered)
        self.assertIn("<#99>", rendered)
        self.assertIn("<@42>", rendered)
        self.assertIn("Test item", rendered)
        self.assertIn("Complete", rendered)
        self.assertIn("<@7>", rendered)

    def test_default_database_path_is_independent_of_launch_directory(self) -> None:
        expected = Path(__file__).resolve().parents[1] / "data" / "orders.sqlite3"

        self.assertEqual(_resolve_database_path(None), expected)

    def test_relative_database_path_is_resolved_from_bot_directory(self) -> None:
        expected = Path(__file__).resolve().parents[1] / "custom.sqlite3"

        self.assertEqual(_resolve_database_path("custom.sqlite3"), expected)

    def test_void_and_vouch_channels_are_stored_independently(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = OrderDatabase(Path(directory) / "orders.sqlite3")
            database.initialize()

            database.set_vouch_channel(guild_id=1, channel_id=10)
            database.set_voided_channel(guild_id=1, channel_id=20)

            self.assertEqual(database.get_vouch_channel(guild_id=1), 10)
            self.assertEqual(database.get_voided_channel(guild_id=1), 20)

    def test_autoresponder_add_edit_and_remove(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = OrderDatabase(Path(directory) / "orders.sqlite3")
            database.initialize()

            database.add_autoresponder(
                guild_id=1,
                trigger="Hello",
                response_text="Welcome!",
                image_url=None,
            )

            autoresponder = database.get_autoresponder(
                guild_id=1,
                trigger="hello",
            )
            self.assertIsNotNone(autoresponder)
            self.assertEqual(autoresponder["response_text"], "Welcome!")

            self.assertTrue(
                database.edit_autoresponder(
                    guild_id=1,
                    trigger="HELLO",
                    response_text="Welcome back!",
                    image_url="https://example.com/image.png",
                )
            )
            autoresponder = database.get_autoresponder(guild_id=1, trigger="Hello")
            self.assertEqual(autoresponder["response_text"], "Welcome back!")
            self.assertEqual(
                autoresponder["image_url"],
                "https://example.com/image.png",
            )

            self.assertTrue(database.remove_autoresponder(guild_id=1, trigger="hello"))
            self.assertIsNone(database.get_autoresponder(guild_id=1, trigger="hello"))

    def test_autoresponder_deletes_trigger_before_sending_response(self) -> None:
        events: list[str] = []
        message = Mock()
        message.author.bot = False
        message.guild.id = 1
        message.content = "hello"
        message.id = 123
        message.channel.id = 2
        message.delete = AsyncMock(side_effect=lambda: events.append("delete"))
        message.channel.send = AsyncMock(
            side_effect=lambda **kwargs: events.append("send")
        )
        bot = SimpleNamespace(process_commands=AsyncMock())

        with patch("bot.database") as mock_database:
            mock_database.get_autoresponder.return_value = {
                "response_text": "Welcome!",
                "image_url": None,
            }
            mock_database.get_sticky.return_value = None

            asyncio.run(OrderBot.on_message(bot, message))

        self.assertEqual(events, ["delete", "send"])
        message.channel.send.assert_awaited_once()
        sent_response = message.channel.send.await_args.kwargs
        self.assertEqual(sent_response["content"], "Welcome!")
        self.assertIsNone(sent_response["embed"])
        self.assertFalse(sent_response["allowed_mentions"].everyone)
        self.assertFalse(sent_response["allowed_mentions"].users)
        self.assertFalse(sent_response["allowed_mentions"].roles)


if __name__ == "__main__":
    unittest.main()
