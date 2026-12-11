#!/usr/bin/env python3
"""
Tests for telegram_chat_id.py — no network, no token needed.

    python3 -m unittest test_telegram_chat_id.py -v
"""

import unittest

import telegram_chat_id as t


class NormaliseTargetTest(unittest.TestCase):
    def test_accepts_every_common_form(self):
        for raw, want in [
            ("@bursa_insider", "@bursa_insider"),
            ("bursa_insider", "@bursa_insider"),
            ("t.me/bursa_insider", "@bursa_insider"),
            ("https://t.me/bursa_insider", "@bursa_insider"),
            ("http://t.me/bursa_insider/", "@bursa_insider"),
            ("  @bursa_insider  ", "@bursa_insider"),
        ]:
            self.assertEqual(t._normalise_target(raw), want, raw)


class ChatsFromUpdatesTest(unittest.TestCase):
    def test_empty_and_none(self):
        self.assertEqual(t.chats_from_updates(None), [])
        self.assertEqual(t.chats_from_updates([]), [])

    def test_channel_post_is_found(self):
        updates = [{
            "update_id": 1,
            "channel_post": {"chat": {"id": -1001234567890,
                                      "type": "channel",
                                      "title": "Bursa Insider"}},
        }]
        chats = t.chats_from_updates(updates)
        self.assertEqual(len(chats), 1)
        self.assertEqual(chats[0]["id"], -1001234567890)

    def test_duplicates_collapse_and_order_is_preserved(self):
        updates = [
            {"message": {"chat": {"id": 111, "type": "private", "first_name": "Me"}}},
            {"channel_post": {"chat": {"id": -100, "type": "channel", "title": "A"}}},
            {"channel_post": {"chat": {"id": -100, "type": "channel", "title": "A"}}},
            {"message": {"chat": {"id": 111, "type": "private", "first_name": "Me"}}},
        ]
        ids = [c["id"] for c in t.chats_from_updates(updates)]
        self.assertEqual(ids, [111, -100])

    def test_my_chat_member_and_edited_posts_count(self):
        updates = [
            {"my_chat_member": {"chat": {"id": -100222, "type": "channel",
                                         "title": "B"}}},
            {"edited_channel_post": {"chat": {"id": -100333, "type": "channel",
                                              "title": "C"}}},
        ]
        self.assertEqual([c["id"] for c in t.chats_from_updates(updates)],
                         [-100222, -100333])

    def test_junk_is_ignored(self):
        updates = [
            {"update_id": 5},
            {"message": {}},
            {"message": {"chat": {}}},
            {"message": {"chat": {"id": None}}},
            "not-a-dict",
        ]
        self.assertEqual(t.chats_from_updates(updates), [])


class FormattingTest(unittest.TestCase):
    def test_describe_includes_id_type_title_and_username(self):
        line = t.describe({"id": -100999, "type": "channel",
                           "title": "FX Signals", "username": "fx_signals"})
        self.assertIn("-100999", line)
        self.assertIn("channel", line)
        self.assertIn("FX Signals", line)
        self.assertIn("@fx_signals", line)

    def test_describe_without_username(self):
        line = t.describe({"id": -100999, "type": "channel", "title": "Private"})
        self.assertIn("-100999", line)
        self.assertNotIn("@", line)

    def test_env_block_numeric_first_then_username_comment(self):
        block = t.env_block({"id": -100999, "title": "X", "username": "xyz"})
        self.assertEqual(block.splitlines()[0], "TELEGRAM_CHAT_ID=-100999")
        self.assertIn("# or: TELEGRAM_CHAT_ID=@xyz", block)

    def test_env_block_private_channel_has_no_username_line(self):
        block = t.env_block({"id": -100999, "title": "X"})
        self.assertEqual(block, "TELEGRAM_CHAT_ID=-100999")


class ApiTest(unittest.TestCase):
    def test_missing_token_exits_1(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": ""}, clear=False):
            self.assertEqual(t.main(["--token", ""]), 1)

    def test_placeholder_token_is_rejected(self):
        self.assertEqual(t.main(["--token", "123456789:your-telegram-bot-token-here"]), 1)

    def test_telegram_error_is_reported_not_raised(self):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=t.TelegramError(
                "getMe", "Unauthorized", 401)):
            self.assertEqual(t.main(["--token", "1:realish"]), 1)

    def test_no_visible_chats_exits_2(self):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=[{"username": "mybot"}, {}, []]):
            self.assertEqual(t.main(["--token", "1:realish"]), 2)

    def test_channel_post_prints_env_line(self):
        from unittest import mock
        updates = [{"channel_post": {"chat": {"id": -100555, "type": "channel",
                                              "title": "Bursa", "username": "bursa"}}}]
        with mock.patch.object(t, "api",
                               side_effect=[{"username": "mybot"}, {}, updates]), \
             mock.patch("builtins.print") as out:
            self.assertEqual(t.main(["--token", "1:realish"]), 0)
        printed = "\n".join(str(c.args[0]) for c in out.call_args_list if c.args)
        self.assertIn("TELEGRAM_CHAT_ID=-100555", printed)

    def test_target_uses_getchat(self):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=[
                {"username": "mybot"}, {}, {"id": -100777, "type": "channel",
                                            "title": "Idx", "username": "idx"}]), \
             mock.patch("builtins.print") as out:
            self.assertEqual(t.main(["--token", "1:realish", "t.me/idx"]), 0)
        printed = "\n".join(str(c.args[0]) for c in out.call_args_list if c.args)
        self.assertIn("TELEGRAM_CHAT_ID=-100777", printed)


class SendTestTest(unittest.TestCase):
    """--send-test uses the same sendMessage path as the live bots."""

    def _run(self, argv, api_side_effect):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=api_side_effect), \
             mock.patch("builtins.print") as out:
            code = t.main(["--token", "1:realish", "--send-test", *argv])
        printed = "\n".join(str(c.args[0]) for c in out.call_args_list if c.args)
        return code, printed

    def test_delivered_reports_message_id(self):
        code, printed = self._run(
            ["@chan"],
            [{"username": "mybot"}, {}, {"id": -100777, "type": "channel",
                                         "title": "Idx", "username": "idx"},
             {"message_id": 42, "chat": {"id": -100777, "title": "Idx"}}])
        self.assertEqual(code, 0)
        self.assertIn("DELIVERED", printed)
        self.assertIn("42", printed)

    def test_uses_telegram_chat_id_when_no_target(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "-100555"}, clear=False), \
             mock.patch.object(t, "api", side_effect=[
                 {"username": "mybot"}, {},
                 {"message_id": 7, "chat": {"id": -100555, "title": "B"}}]) as api, \
             mock.patch("builtins.print") as out:
            self.assertEqual(t.main(["--token", "1:realish", "--send-test"]), 0)
        self.assertEqual(api.call_args_list[-1].args[1], "sendMessage")
        self.assertEqual(api.call_args_list[-1].args[2]["chat_id"], "-100555")
        self.assertIn("delivered", "\n".join(
            str(c.args[0]) for c in out.call_args_list if c.args).lower())

    def test_no_chat_configured_is_an_error(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"TELEGRAM_CHAT_ID": ""}, clear=False), \
             mock.patch.object(t, "api", side_effect=[{"username": "mybot"}, {}]), \
             mock.patch("builtins.print"):
            self.assertEqual(t.main(["--token", "1:realish", "--send-test"]), 1)

    def test_not_enough_rights_is_reported_with_hint(self):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=[
                {"username": "mybot"}, {},
                {"id": -100777, "type": "channel", "title": "Idx"},
                t.TelegramError("sendMessage",
                                "Bad Request: not enough rights to send text "
                                "messages to the chat", 400)]), \
             mock.patch("builtins.print") as out:
            code = t.main(["--token", "1:realish", "@idx", "--send-test"])
        self.assertEqual(code, 1)
        err = " ".join(str(a) for c in out.call_args_list for a in c.args).lower()
        self.assertIn("administrator", err)
        self.assertIn("post messages", err)

    def test_chat_not_found_is_reported(self):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=[
                {"username": "mybot"}, {},
                {"id": -100777, "type": "channel", "title": "Idx"},
                t.TelegramError("sendMessage", "Bad Request: chat not found", 400)]), \
             mock.patch("builtins.print") as out:
            self.assertEqual(t.main(["--token", "1:realish", "@nope", "--send-test"]), 1)
        err = " ".join(str(a) for c in out.call_args_list for a in c.args).lower()
        self.assertIn("chat id is wrong", err)

    def test_getchat_failure_explains_it(self):
        from unittest import mock
        with mock.patch.object(t, "api", side_effect=[
                {"username": "mybot"}, {},
                t.TelegramError("getChat", "Bad Request: chat not found", 400)]), \
             mock.patch("builtins.print") as out:
            self.assertEqual(t.main(["--token", "1:realish", "@nope"]), 1)
        err = " ".join(str(a) for c in out.call_args_list for a in c.args).lower()
        self.assertIn("admin", err)

    def test_probe_text_says_it_is_not_a_signal(self):
        self.assertIn("No signal was sent", t.SEND_TEST_TEXT)
        self.assertIn("market stack", t.SEND_TEST_TEXT)


if __name__ == "__main__":
    unittest.main()
