import json
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

import reserver as bot
from test_reserver import resource


DAY = "2027-01-04"
MOUAZ = bot.Account("matin@example.test", "login-matin", "test")
ZYAD = bot.Account("apres-midi@example.test", "login-apres-midi", "test")
MORNING = bot.FixedSlot("Mouaz", MOUAZ, 690, 870, True)
AFTERNOON = bot.FixedSlot("Zyad", ZYAD, 870, 1050, False)


class FixedSlotTests(unittest.TestCase):
    def test_selects_two_distinct_accounts_regardless_of_legacy_order(self):
        retired = bot.Account("ancien@example.test", "ancien", "test")
        env = {"ACCOUNTS_JSON": json.dumps([vars(retired), vars(MOUAZ)]),
               "BU_MOUAZ_USER": MOUAZ.username.upper(),
               "BU_ZYAD": json.dumps(vars(ZYAD))}
        self.assertEqual(bot.load_reservation_accounts(env), (MOUAZ, ZYAD))
        del env["BU_ZYAD"]
        with self.assertRaisesRegex(ValueError, "BU_ZYAD"):
            bot.load_reservation_accounts(env)
        env["BU_ZYAD"] = json.dumps(vars(MOUAZ))
        with self.assertRaisesRegex(ValueError, "distincts"):
            bot.load_reservation_accounts(env)

    def test_morning_requires_the_entire_slot_in_sud_4(self):
        alternative = resource("RDC Sud n°5")
        self.assertIsNone(bot.plan_fixed_slot(MORNING, [alternative], [], 3)[0])
        self.assertIsNone(bot.plan_fixed_slot(MORNING, [resource(unavailable=(840,)), alternative], [], 3)[0])
        self.assertEqual(bot.plan_fixed_slot(MORNING, [alternative, resource()], [], 3)[0], resource())

    def test_afternoon_accepts_another_sud_or_nord_room(self):
        nord = resource("Étage Nord n°21")
        partial = resource("RDC Sud n°5", unavailable=(1020,))
        self.assertEqual(bot.plan_fixed_slot(AFTERNOON, [resource(), partial, nord], [], 3)[0], nord)
        self.assertIsNone(bot.plan_fixed_slot(AFTERNOON, [resource(), resource("RDC Est n°2")], [], 3)[0])

    def test_account_room_and_times_must_all_match(self):
        booking = bot.Booking(MOUAZ.email, DAY, 690, 870, "RDC Sud n°4", "confirmed")
        self.assertTrue(MORNING.matches(booking))
        self.assertFalse(AFTERNOON.matches(booking))
        booking.account = ZYAD.email
        self.assertFalse(MORNING.matches(booking))
        self.assertIsNone(bot.plan_fixed_slot(MORNING, [resource()], [booking], 3)[0])

    def test_adjacent_morning_does_not_block_zyad_but_zyads_other_booking_uses_quota(self):
        morning = bot.Booking(MOUAZ.email, DAY, 690, 870, "RDC Sud n°4", "confirmed")
        room = resource("RDC Sud n°5")
        self.assertEqual(bot.plan_fixed_slot(AFTERNOON, [room], [morning], 3)[0], room)
        later = bot.Booking(ZYAD.email, DAY, 1050, 1080, room["resource_name"], "uncertain")
        self.assertIsNone(bot.plan_fixed_slot(AFTERNOON, [room], [morning, later], 3)[0])

    def test_scheduled_target_is_exactly_fourteen_days_even_on_weekends(self):
        self.assertEqual(bot.date_selection("", 14, date(2027, 1, 2), include_weekends=True),
                         ["2027-01-16"])


class FixedConfirmationTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_nonmatching_requests_are_never_confirmed(self):
        stamp = time.time()
        legacy = bot.Booking(MOUAZ.email, DAY, 690, 840, "RDC Sud n°4", "pending", stamp)
        wanted = bot.Booking(MOUAZ.email, DAY, 690, 870, "RDC Sud n°4", "pending", stamp)
        mailbox = AsyncMock()
        mailbox.messages.return_value = [(legacy, "legacy"), (wanted, "wanted")]
        with tempfile.TemporaryDirectory() as directory:
            journal = bot.Journal(Path(directory) / "journal.json")
            with patch.object(bot, "confirm", AsyncMock(return_value=True)) as confirm:
                await bot.reconcile([mailbox], journal, [DAY], None, True, (MORNING, AFTERNOON))
        confirm.assert_awaited_once_with(None, "wanted")
        self.assertEqual(legacy.status, "pending")
        self.assertEqual(wanted.status, "confirmed")
