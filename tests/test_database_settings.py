import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call, patch

from bot import (
    OrderDatabase,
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


if __name__ == "__main__":
    unittest.main()
