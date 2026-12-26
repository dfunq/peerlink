"""Tests for the chat layer: chatlink, discordlink's shared calls, and the daemon's dispatcher, against a fake
Discord REST API. Run: python3 -m unittest discover -s plugin/daemon"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testdirs  # noqa: E402,F401  (the run's temp folders go when it ends)
os.environ["PEERLINK_HOME"] = tempfile.mkdtemp(prefix="peerlink-chat-test-")

import chatlink  # noqa: E402
import discordlink  # noqa: E402
import owner_pairing  # noqa: E402
import peerlinkd  # noqa: E402


class FakeDiscord:
    """Stands in for discordlink.call: records each call and answers a post with a fresh message id."""

    def __init__(self):
        self.calls, self.n = [], 0

    def __call__(self, token, method, path, body=None, retried=False, files=None):
        self.calls.append((token, method, path, body, files))
        if method == "POST" and path.endswith("/messages"):
            self.n += 1
            return {"id": str(1000 + self.n)}
        return None


class ChatTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDiscord()
        self.real_call, discordlink.call = discordlink.call, self.fake
        peerlinkd.discord.update({"token": "tok", "enabled": True})

    def tearDown(self):
        discordlink.call = self.real_call
        peerlinkd.discord.update({"token": ""})
        peerlinkd.discord_bot[0] = None

    def test_platform_from_channel_id(self):
        self.assertEqual(chatlink.platform("123456789012345678"), "discord")
        self.assertEqual(chatlink.platform("tg:-1001234"), "telegram")
        self.assertEqual(chatlink.platform("slack:C0123"), "slack")
        self.assertEqual(chatlink.platform("dm"), "discord")
        self.assertEqual(chatlink.name("tg:5"), "Telegram")
        self.assertTrue(issubclass(discordlink.DiscordError, chatlink.ChatError))

    def test_post_splits_and_puts_buttons_on_the_last_part(self):
        sent = peerlinkd.chat_post("42", "x" * 3000, "7", peerlinkd.choices(["Yes", "No"], "pl:m9"))
        self.assertEqual(sent, "1002")  # the last part's id, where the buttons are
        first, last = self.fake.calls[0][3], self.fake.calls[1][3]
        self.assertEqual(first["message_reference"]["message_id"], "7")
        self.assertNotIn("components", first)
        self.assertNotIn("message_reference", last)
        ids = [b["custom_id"] for b in last["components"][0]["components"]]
        self.assertEqual(ids, ["pl:m9:0", "pl:m9:1"])
        self.assertEqual(self.fake.calls[0][2], "/channels/42/messages")

    def test_clear_buttons(self):
        peerlinkd.chat_clear_buttons("42", "1001")
        self.assertEqual(self.fake.calls, [("tok", "PATCH", "/channels/42/messages/1001", {"components": []}, None)])

    def test_answer_press_highlights_the_pick_clears_or_tells_privately(self):
        rows = [{"type": 1, "components": [{"custom_id": "pt:t1:0", "style": 1}, {"custom_id": "pt:t1:1", "style": 1}]}]
        press = {"id": "i1", "token": "it", "custom_id": "pt:t1:1", "channel_id": "42", "message": {"components": rows}}
        peerlinkd.chat_answer_press(press)
        _, _, path, body, _ = self.fake.calls[-1]
        self.assertEqual(path, "/interactions/i1/it/callback")
        self.assertEqual(body["type"], 7)
        self.assertEqual([(b["disabled"], b["style"]) for b in body["data"]["components"][0]["components"]], [(True, 2), (True, 3)])
        peerlinkd.chat_answer_press(press, clear=True)
        self.assertEqual(self.fake.calls[-1][3], {"type": 7, "data": {"components": []}})
        peerlinkd.chat_answer_press(press, "Task t1 is already done.")
        self.assertEqual(self.fake.calls[-1][3], {"type": 4, "data": {"content": "Task t1 is already done.", "flags": 64}})

    def test_platforms_not_set_up_are_refused(self):
        with self.assertRaises(chatlink.ChatError):
            peerlinkd.chat_post("tg:5", "hi")
        peerlinkd.discord["token"] = ""
        with self.assertRaises(chatlink.ChatError):
            peerlinkd.chat_post("42", "hi")
        peerlinkd.chat_react("42", "1", "👀")  # a courtesy: no error, and nothing sent
        self.assertEqual(self.fake.calls, [])

    def test_labels_name_the_platform(self):
        self.assertEqual(peerlinkd.chat_via("42", "Alex"), "Discord (Alex)")
        self.assertEqual(peerlinkd.chat_via("slack:C1", "Alex"), "Slack (Alex)")
        self.assertEqual(peerlinkd.discord_channel_label("tg:5"), "Telegram")

    def test_a_channel_can_name_one_of_the_agents_sharing_a_folder(self):
        peerlinkd.load_config()  # PEERLINK_HOME is a fresh temp folder: the defaults
        now = peerlinkd.time.time()
        for sid, name in (("s-notes", "notes"), ("s-tg", "telegram")):
            peerlinkd.sessions[sid] = {"id": sid, "name": name, "cwd": "/x/Notes", "last_seen": now}
        self.addCleanup(lambda: [peerlinkd.sessions.pop(k, None) for k in ("s-notes", "s-tg")])
        route = peerlinkd.clean_route({"channel_id": "tg:5", "agents": [
            {"cwd": "/x/Notes", "name": "telegram", "receives": True, "sends": True},
            {"cwd": "/x/Notes", "receives": False, "sends": True}]})  # a folder alone, as before 0.8.64
        self.assertEqual(len(route["agents"]), 2)
        peerlinkd.discord["routes"] = [route]
        self.addCleanup(lambda: peerlinkd.discord.update({"routes": []}))
        self.assertEqual(peerlinkd.entry_agent(route["agents"][0])["id"], "s-tg")
        self.assertEqual(peerlinkd.entry_agent(route["agents"][1])["id"], "s-notes")  # the folder's own agent
        self.assertTrue(peerlinkd.routes_for("/x/Notes", "telegram")[0]["master"])
        self.assertFalse(peerlinkd.routes_for("/x/Notes", "notes")[0]["master"])
        self.assertEqual(peerlinkd.channel_agent("tg:5", False)["id"], "s-tg")
        # Not running, the named agent's message waits for it by name, not for another agent in its folder.
        peerlinkd.sessions["s-tg"]["last_seen"] = 0
        msg = {"id": "m-test", "text": "hi", "to_cwd": "/x/Notes"}
        self.assertIsNone(peerlinkd.queue_for_entry(route["agents"][0], msg))
        self.assertEqual(msg["to"], "agent:telegram")
        peerlinkd.inboxes.pop("agent:telegram", None)

    def test_a_message_held_for_one_not_running_tells_the_channel_and_the_spaces_lead(self):
        peerlinkd.load_config()
        kept, next_id = list(peerlinkd.messages), peerlinkd.next_msg[0]
        self.addCleanup(lambda: (peerlinkd.messages.__setitem__(slice(None), kept), peerlinkd.next_msg.__setitem__(0, next_id),
                                 peerlinkd.reaction_jobs.clear()))
        now = peerlinkd.time.time()
        peerlinkd.sessions["s-boss"] = {"id": "s-boss", "name": "boss", "cwd": "/x/boss", "last_seen": now, "agent": "a-boss"}
        peerlinkd.agents["a-notes"] = {"id": "a-notes", "name": "notes", "cwd": "/x/Notes", "space": "team", "seen": now}
        spaces, leads = peerlinkd.config.get("folder_spaces"), peerlinkd.config.get("space_leads")
        peerlinkd.config["folder_spaces"] = {"/x/boss": "team"}
        peerlinkd.config["space_leads"] = {"team": {"cwd": "/x/boss", "how": "set"}}
        self.addCleanup(lambda: (peerlinkd.config.update(folder_spaces=spaces or {}, space_leads=leads or {}), peerlinkd.agents.pop("a-notes", None),
                                 peerlinkd.sessions.pop("s-boss", None), [peerlinkd.inboxes.pop(k, None) for k in ("s-boss", "agent:notes")]))
        peerlinkd.discord["routes"] = [peerlinkd.clean_route({"channel_id": "77", "agents": [
            {"cwd": "/x/Notes", "name": "notes", "receives": True, "sends": True}]})]
        self.addCleanup(lambda: peerlinkd.discord.update({"routes": []}))
        peerlinkd.discord_bot[0] = type("Bot", (), {"reads_messages": True, "channel_name": lambda self, c: "team"})()

        def say(post):
            peerlinkd.on_discord({"channel_id": "77", "message_id": post, "author": "you", "text": "private words", "dm": False,
                                  "mentioned": False, "ref": "", "files": [], "bot": False})
            return next(c[3]["content"] for c in reversed(self.fake.calls) if c[0] and c[2].endswith("/messages"))

        told = say("p1")
        self.assertIn("nobody is there to read this", told)
        self.assertIn("boss has been told", told)
        self.assertEqual([m["text"] for m in peerlinkd.inboxes["agent:notes"]], ["private words"])
        note, = peerlinkd.inboxes["s-boss"]
        self.assertIn("wrote to notes", note["text"])
        self.assertNotIn("private words", note["text"])
        peerlinkd.sessions["s-boss"]["last_seen"] = 0  # no lead running either: the channel isn't told one was
        self.assertNotIn("has been told", say("p2"))
        self.assertEqual(len(peerlinkd.inboxes["s-boss"]), 1)

    def test_every_agent_ticked_to_receive_gets_a_message_that_names_none_and_a_named_one_goes_to_that_one(self):
        peerlinkd.load_config()
        kept, next_id = list(peerlinkd.messages), peerlinkd.next_msg[0]
        self.addCleanup(lambda: (peerlinkd.messages.__setitem__(slice(None), kept), peerlinkd.next_msg.__setitem__(0, next_id),
                                 peerlinkd.reaction_jobs.clear(), peerlinkd.tasks.clear()))
        now = peerlinkd.time.time()
        for sid, name, cwd in (("s-hq", "hq", "/x/hq"), ("s-notes", "notes", "/x/Notes"), ("s-quiet", "quiet", "/x/quiet")):
            peerlinkd.sessions[sid] = {"id": sid, "name": name, "cwd": cwd, "last_seen": now}
        self.addCleanup(lambda: [peerlinkd.sessions.pop(k, None) or peerlinkd.inboxes.pop(k, None) for k in ("s-hq", "s-notes", "s-quiet")])
        peerlinkd.discord["routes"] = [peerlinkd.clean_route({"channel_id": "77", "agents": [
            {"cwd": "/x/hq", "receives": True, "sends": True},
            {"cwd": "/x/Notes", "name": "notes", "receives": True, "sends": False},
            {"cwd": "/x/quiet", "receives": False, "sends": True}]})]
        self.addCleanup(lambda: peerlinkd.discord.update({"routes": []}))
        peerlinkd.discord_bot[0] = type("Bot", (), {"reads_messages": True, "channel_name": lambda self, c: "team"})()
        n = [0]

        def say(text):
            n[0] += 1
            peerlinkd.on_discord({"channel_id": "77", "message_id": f"p{n[0]}", "author": "you", "text": text, "dm": False,
                                  "mentioned": False, "ref": "", "files": [], "bot": False})

        def got(sid):
            return [m["text"] for m in peerlinkd.inboxes.get(sid, [])]

        say("test")
        self.assertEqual((got("s-hq"), got("s-quiet")), (["test"], []))
        self.assertTrue(got("s-notes")[0].startswith("test\n\n(You receive in this channel but don't send there"))
        copies = [m for m in peerlinkd.messages if m.get("discord", {}).get("message_id") == "p1"]
        self.assertEqual(len({m["id"] for m in copies}), 2)  # each its own message
        # notes receives but doesn't send: it reads along, and only hq, which sends, answers there.
        hq, notes = (next(m for m in copies if m["to_cwd"] == c) for c in ("/x/hq", "/x/Notes"))
        self.assertEqual((hq["expects_reply"], notes["expects_reply"]), (True, False))
        self.assertFalse(any(j[1] == "p1" and j[3] for j in peerlinkd.reaction_jobs if notes["id"] in peerlinkd.reactions))
        posts = len(self.fake.calls)
        refused = peerlinkd.send_discord(peerlinkd.sessions["s-notes"], "user", "me too", notes, 0)
        self.assertEqual(refused[0], 403)
        self.assertEqual(len(self.fake.calls), posts)  # nothing posted
        self.assertEqual(peerlinkd.send_discord(peerlinkd.sessions["s-hq"], "user", "on it", hq, 0)[0], 200)
        say("@notes only you")
        say("Task: rotate the key")
        self.assertEqual(got("s-notes")[1], "only you")  # named, it answers there
        named = next(m for m in peerlinkd.messages if m.get("discord", {}).get("message_id") == "p2")
        self.assertTrue(named["expects_reply"])
        self.assertEqual(peerlinkd.send_discord(peerlinkd.sessions["s-notes"], "user", "here", named, 0)[0], 200)
        self.assertEqual(got("s-hq"), ["test", "Task: rotate the key"])  # a task has one owner: the first receiver

    def test_a_reaction_on_a_post_several_messages_share_comes_off_only_when_none_has_it(self):
        jobs = peerlinkd.reaction_jobs
        jobs.clear()
        self.addCleanup(lambda: (jobs.clear(), [peerlinkd.reactions.pop(i, None) or peerlinkd.reaction_posts.pop(i, None) for i in ("ra", "rb")]))
        a, b = ({"id": i, "discord": {"channel_id": "77", "message_id": "p9"}} for i in ("ra", "rb"))
        peerlinkd.set_reaction(a, "👀")
        peerlinkd.set_reaction(b, "👀")
        peerlinkd.set_reaction(a, "🤔")
        peerlinkd.set_reaction(b, "🤔")
        peerlinkd.set_reaction(a, "👀")
        # (take off, put on) for each: 👀 stays while b still has it, and comes off when b moves on too.
        self.assertEqual([j[2:] for j in jobs], [(None, "👀"), (None, None), (None, "🤔"), ("👀", None), (None, "👀")])

    def test_same_folder_sees_through_symlinks_slashes_and_unicode_forms(self):
        import unicodedata
        tmp = tempfile.mkdtemp()
        real = os.path.join(tmp, unicodedata.normalize("NFC", "Shared drive caf\u00e9"))
        os.makedirs(real)
        os.symlink(real, os.path.join(tmp, "link"))
        self.assertTrue(peerlinkd.same_folder(real, os.path.join(tmp, "link")))
        self.assertTrue(peerlinkd.same_folder(real, real + "/"))
        self.assertTrue(peerlinkd.same_folder(real, unicodedata.normalize("NFD", real)))
        self.assertFalse(peerlinkd.same_folder(real, tmp))

    def test_a_conversation_is_both_ends_of_every_message_in_the_log(self):
        log = peerlinkd.MESSAGES_PATH
        self.addCleanup(lambda: [os.remove(f) for f in (log, log + ".1") if os.path.exists(f)])
        rows = [(log + ".1", {"id": "m1", "ts": 1, "from": "s1", "from_name": "hq", "to": "s2", "to_name": "services", "text": "a"}),
                (log, {"id": "m2", "ts": 2, "from": "s3", "from_name": "services", "to": "s4", "to_name": "Hq", "text": "b"}),
                (log, {"id": "m2", "status": "delivered"}),  # an update to m2, as the daemon appends them
                (log, {"id": "m3", "ts": 3, "from": "discord:tg:5", "from_name": "Alex on Telegram", "to": "s4", "to_name": "hq", "text": "c"})]
        for path, row in rows:
            with open(path, "a") as f:
                f.write(peerlinkd.json.dumps(row) + "\n")
        both = peerlinkd.conversation("n:services", "n:hq")  # by name: the same pair after a /clear
        self.assertEqual([(m["id"], m.get("status")) for m in both], [("m1", None), ("m2", "delivered")])
        self.assertEqual([m["id"] for m in peerlinkd.conversation("n:hq", "discord:tg:5")], ["m3"])

    def test_a_thread_under_an_open_task_may_run_three_times_as_long(self):
        peerlinkd.load_config()
        peerlinkd.config["max_hops"] = 10
        now = peerlinkd.time.time()
        for sid, name in (("s-lead", "lead"), ("s-work", "worker")):
            peerlinkd.sessions[sid] = {"id": sid, "name": name, "cwd": "/x/" + name, "last_seen": now}
        peerlinkd.tasks["t-hop"] = {"id": "t-hop", "status": "in_progress"}
        # The task, then twelve replies between the lead and its worker; the last is the lead's, at hop 12.
        thread = [{"id": "h0", "task": "t-hop", "hops": 0, "from": "s-lead", "to": "s-work", "reply_to": None}]
        for n in range(1, 13):
            a, b = ("s-work", "s-lead") if n % 2 else ("s-lead", "s-work")
            thread.append({"id": f"h{n}", "hops": n, "from": a, "to": b, "reply_to": f"h{n - 1}", "expects_reply": False})
        peerlinkd.messages.extend(thread)

        def cleanup():
            for k in ("s-lead", "s-work"):
                peerlinkd.sessions.pop(k, None)
                peerlinkd.inboxes.pop(k, None)
            peerlinkd.tasks.pop("t-hop", None)
            peerlinkd.messages[:] = [m for m in peerlinkd.messages if m not in thread and not str(m.get("text", "")).startswith("status")]
        self.addCleanup(cleanup)
        self.assertEqual(peerlinkd.hop_limit(thread[-1]), (30, "t-hop"))
        status, out = peerlinkd.send({"from": "s-work", "reply_to": "h12", "text": "status: run timed at 4 min"})
        self.assertEqual(status, 200, out)
        # Once the task is done, the thread has the usual limit, and the refusal says what to do.
        peerlinkd.tasks["t-hop"]["status"] = "done"
        self.assertEqual(peerlinkd.hop_limit(thread[-1]), (10, ""))
        status, out = peerlinkd.send({"from": "s-work", "reply_to": "h12", "text": "status: again"})
        self.assertEqual(status, 429)
        self.assertIn("max_hops=10", out["error"])
        # A thread a lead began with a fresh message naming the task counts too: it runs between requester and owner.
        peerlinkd.tasks["t-hop"].update({"status": "open", "owner_cwd": "/x/worker", "requester": {"id": "s-lead", "cwd": "/x/lead"}})
        side = {"id": "h-side", "hops": 12, "from": "s-lead", "to": "s-work", "from_cwd": "/x/lead", "to_cwd": "/x/worker", "reply_to": None}
        self.assertEqual(peerlinkd.hop_limit(side), (30, "t-hop"))
        self.assertEqual(peerlinkd.hop_limit({**side, "to_cwd": "/x/other"}), (10, ""))
        peerlinkd.config["max_hops"] = 3
        status, out = peerlinkd.send({"from": "s-work", "reply_to": "h12", "text": "status: once more"})
        self.assertIn("task t-hop hit its 9-reply limit", out["error"])

    def test_an_agent_above_a_folder_can_cancel_its_schedules(self):
        c = {"id": "c-orphan", "status": "active", "folder": "/x/auth/apps/loop", "agent": "", "cron": "40 10 * * *",
             "requester": {"id": "s-gone", "name": "loop", "cwd": "/x/auth/apps/loop"}, "discord_out": {}}
        peerlinkd.schedules["c-orphan"] = c
        self.addCleanup(lambda: peerlinkd.schedules.pop("c-orphan", None))
        status, out = peerlinkd.cancel_schedule("c-orphan", {"id": "s-side", "name": "side", "cwd": "/x/auth/apps/lo"})
        self.assertEqual(status, 403)  # a folder whose name only starts the same isn't above it
        self.assertIn("isn't your folder or inside it", out["error"])
        status, _ = peerlinkd.cancel_schedule("c-orphan", {"id": "s-core", "name": "core", "cwd": "/x/auth"})
        self.assertEqual(status, 200)
        self.assertEqual(c["status"], "cancelled")

    def test_a_schedule_with_a_playbook_sends_it_as_it_reads_at_each_run(self):
        book = os.path.join(os.environ["PEERLINK_HOME"], "PLAYBOOK.md")
        with open(book, "w") as f:
            f.write("1. Check the queue.")
        # A relative path is the schedule's folder's (the asking agent's, when an agent asks).
        status, out = peerlinkd.create_schedule({"folder": os.path.dirname(book), "prompt_file": "PLAYBOOK.md", "cron": "0 * * * *", "start": False})
        self.assertEqual(status, 200, out)
        c = peerlinkd.schedules[out["schedule"]["id"]]
        self.assertEqual(c["prompt_file"], book)
        self.addCleanup(lambda: peerlinkd.schedules.pop(c["id"], None))
        self.assertTrue(c["prompt"].startswith("Follow the playbook"))
        with open(book, "a") as f:
            f.write("\n2. Never merge on Fridays.")  # a rule added after it was scheduled
        with peerlinkd.lock:
            peerlinkd.fire_schedule(c, peerlinkd.time.time())
        sent = [m for q in peerlinkd.inboxes.values() for m in q if m.get("from_name") == f"schedule {c['id']}"]
        self.assertIn("2. Never merge on Fridays.", sent[-1]["text"])
        os.remove(book)
        with peerlinkd.lock:
            peerlinkd.fire_schedule(c, peerlinkd.time.time())
        sent = [m for q in peerlinkd.inboxes.values() for m in q if m.get("from_name") == f"schedule {c['id']}"]
        self.assertIn("couldn't be read", sent[-1]["text"])
        status, out = peerlinkd.create_schedule({"folder": os.path.dirname(book), "prompt_file": "/nope/PLAYBOOK.md", "cron": "0 * * * *"})
        self.assertIn("no such file", out["error"])


class DiscordUnpairTest(unittest.TestCase):
    """/peerlink unpair: the owner lists paired devices and takes them away from Discord; nobody else can."""

    def setUp(self):
        self.pairs = owner_pairing.Pairings(ask=lambda reason, code, done: done(True, "test"))
        self.real_pairs, peerlinkd.owner_pairs = peerlinkd.owner_pairs, self.pairs
        self.answers = []
        self.real_answer = discordlink.answer_interaction
        discordlink.answer_interaction = lambda iid, itoken, kind, data=None: self.answers.append((kind, data))
        self.bot = discordlink.Bot.__new__(discordlink.Bot)
        self.bot.owner_ids, self.bot.allowed_users, self.bot.log = {"1"}, {"7"}, lambda *a: None
        self.bot.on_command = lambda cmd: self.fail("unpair must not reach the shared command handler")
        self.bot.on_unpair = peerlinkd.on_discord_unpair

    def tearDown(self):
        peerlinkd.owner_pairs = self.real_pairs
        discordlink.answer_interaction = self.real_answer

    def pair(self, device):
        code, out = self.pairs.start(device)
        self.assertEqual(code, 200, out)
        got = self.pairs.poll(out["pair"], out["poll"])[1]
        return out["pair"], {"Authorization": f"Owner {got['token']}"}, got["token"]

    def unpair(self, user="1", pairing=None):
        opts = [{"type": 3, "name": "pairing", "value": pairing}] if pairing is not None else []
        self.bot._command({"type": 2, "id": "i", "token": "t", "channel_id": "50", "guild_id": "9",
                           "member": {"user": {"id": user, "username": "alex"}},
                           "data": {"name": "peerlink", "options": [{"type": 1, "name": "unpair", "options": opts}]}})
        kind, data = self.answers.pop()
        self.assertEqual((kind, data.get("flags")), (4, 64), "only whoever ran it sees the answer")
        return data["content"]

    def test_it_is_registered(self):
        sub = next(o for o in discordlink.SLASH["options"] if o["name"] == "unpair")
        self.assertFalse(sub["options"][0]["required"])

    def test_the_owner_unpairs_and_the_token_stops_working(self):
        pid, h, _ = self.pair("herdr")
        self.assertIsNotNone(self.pairs.check(h))
        self.assertIn(f"Unpaired {pid}", self.unpair(pairing=pid.upper()))
        self.assertIsNone(self.pairs.check(h))  # what the daemon answers 401 to
        self.assertIn("no paired device", self.unpair(pairing=pid))

    def test_an_allowed_user_who_isnt_the_owner_is_refused(self):
        """Paired devices are the owner's remote access: an allowed user can neither list nor revoke them."""
        pid, h, _ = self.pair("herdr")
        for pairing in (pid, "all", None):
            text = self.unpair(user="7", pairing=pairing)
            self.assertIn("Only the bot's owner can unpair", text)
            self.assertNotIn(pid, text)
        self.assertIsNotNone(self.pairs.check(h))
        self.bot.on_autocomplete = lambda cmd: [{"name": pid, "value": pid}]
        self.bot._command({"type": 4, "id": "i", "token": "t", "channel_id": "50", "guild_id": "9",
                           "member": {"user": {"id": "7", "username": "bo"}},
                           "data": {"name": "peerlink", "options": [{"type": 1, "name": "unpair", "options": [
                               {"type": 3, "name": "pairing", "value": "p", "focused": True}]}]}})
        self.assertEqual(self.answers.pop(), (8, {"choices": []}))

    def test_anyone_else_is_refused(self):
        pid, h, _ = self.pair("herdr")
        for pairing in (pid, "all", None):
            self.assertIn("Only the bot's owner", self.unpair(user="2", pairing=pairing))
        self.assertIsNotNone(self.pairs.check(h))

    def test_the_list_shows_no_token_or_hash(self):
        self.assertEqual(self.unpair(), "No device is paired.")
        pid, _, token = self.pair("herdr")
        text = self.unpair()
        self.assertIn(pid, text)
        self.assertIn("herdr", text)
        self.assertIn("last used", text)
        for secret in (token, owner_pairing.digest(token)):
            self.assertNotIn(secret, text)

    def test_all_empties_it(self):
        held = [self.pair(name)[1] for name in ("herdr", "laptop")]
        self.assertIn("Unpaired 2 devices", self.unpair(pairing="all"))
        self.assertEqual(self.pairs.devices(), [])
        for h in held:
            self.assertIsNone(self.pairs.check(h))
        self.assertEqual(self.unpair(), "No device is paired.")

    def test_its_pairing_option_offers_the_devices(self):
        self.pair("herdr")
        got = peerlinkd.on_slash_typing({"sub": "unpair", "focused": "pairing", "options": {"pairing": ""}})
        self.assertEqual([c["value"] for c in got], ["p1", "all"])


if __name__ == "__main__":
    unittest.main()
