"""Tests for secret_santa.py. No test may open a real network connection."""
import json
import socket
import smtplib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Module-level guard: any unmocked network attempt raises.
def _blocked(*args, **kwargs):
    raise RuntimeError("network access is blocked in tests")

smtplib.SMTP = _blocked
smtplib.SMTP_SSL = _blocked
socket.create_connection = _blocked

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import secret_santa as ss


def write_file(path, content):
    path.write_text(content, encoding="utf-8")
    return path


def make_players(names_emails, excludes=None):
    players = []
    for i, (name, email) in enumerate(names_emails):
        exclude = (excludes or {}).get(name, [])
        players.append(ss.Player(name=name, email=email, exclude=exclude))
    return players


def make_config(tmp, user="organiser@example.com", port=587, event=None):
    event = event if event is not None else {"event_name": "Party", "budget": "$50", "date": "2026-12-24"}
    event_lines = "\n".join(f"{k} = {v}" for k, v in event.items())
    content = (
        "[smtp]\n"
        "host = smtp.example.com\n"
        f"port = {port}\n"
        f"user = {user}\n"
        "sender_name = Secret Santa\n\n"
        "[event]\n"
        f"{event_lines}\n"
    )
    return write_file(Path(tmp) / "config.ini", content)


def make_template(tmp, body="Hi $giver,\n\nGift for $receiver ($budget) on $date.\n", subject="Gift ($event_name)"):
    content = f"Subject: {subject}\n\n{body}"
    return write_file(Path(tmp) / "message.txt", content)


def make_players_csv(tmp, rows):
    lines = ["name,email,exclude"]
    for name, email, exclude in rows:
        lines.append(f"{name},{email},{exclude}")
    return write_file(Path(tmp) / "players.csv", "\n".join(lines) + "\n")


class TestAssignment(unittest.TestCase):
    def test_single_cycle_no_self_gift(self):
        players = make_players([(f"P{i}", f"p{i}@example.com") for i in range(6)])
        assignments = ss.build_assignments(players, seed=42)
        self.assertEqual(len(assignments), 6)
        self.assertEqual(set(assignments), {p.name for p in players})
        self.assertEqual(set(assignments.values()), {p.name for p in players})
        for giver, receiver in assignments.items():
            self.assertNotEqual(giver, receiver)
        # single cycle: following the mapping from any start visits everyone
        start = next(iter(assignments))
        seen = []
        cur = start
        for _ in range(len(assignments)):
            seen.append(cur)
            cur = assignments[cur]
        self.assertEqual(len(set(seen)), len(assignments))
        self.assertEqual(cur, start)

    def test_exclusions_respected(self):
        players = make_players(
            [("A", "a@example.com"), ("B", "b@example.com"), ("C", "c@example.com"), ("D", "d@example.com")],
            excludes={"A": ["B"], "B": ["A"], "C": ["D"]},
        )
        for seed in range(20):
            assignments = ss.build_assignments(players, seed=seed)
            for giver, receiver in assignments.items():
                exclude = {e.lower() for e in next(p for p in players if p.name == giver).exclude}
                self.assertNotIn(receiver.lower(), exclude)

    def test_impossible_exclusions_fail(self):
        players = make_players(
            [("A", "a@example.com"), ("B", "b@example.com"), ("C", "c@example.com")],
            excludes={"C": ["A", "B"]},
        )
        with self.assertRaises(ss.SecretSantaError):
            ss.build_assignments(players, seed=1, max_attempts=50)

    def test_seed_reproducible(self):
        players = make_players([(f"P{i}", f"p{i}@example.com") for i in range(5)])
        self.assertEqual(ss.build_assignments(players, seed=7), ss.build_assignments(players, seed=7))


class TestValidation(unittest.TestCase):
    def test_too_few_players(self):
        players = make_players([("A", "a@example.com"), ("B", "b@example.com")])
        with self.assertRaises(ss.SecretSantaError):
            ss.validate_players(players)

    def test_duplicate_names_case_insensitive(self):
        players = make_players([("Alice", "a@example.com"), ("alice", "b@example.com"), ("C", "c@example.com")])
        with self.assertRaises(ss.SecretSantaError):
            ss.validate_players(players)

    def test_duplicate_emails(self):
        players = make_players([("A", "a@example.com"), ("B", "a@example.com"), ("C", "c@example.com")])
        with self.assertRaises(ss.SecretSantaError):
            ss.validate_players(players)

    def test_invalid_email(self):
        players = make_players([("A", "not-an-email"), ("B", "b@example.com"), ("C", "c@example.com")])
        with self.assertRaises(ss.SecretSantaError):
            ss.validate_players(players)

    def test_unknown_exclude(self):
        players = make_players(
            [("A", "a@example.com"), ("B", "b@example.com"), ("C", "c@example.com")],
            excludes={"A": ["Nobody"]},
        )
        with self.assertRaises(ss.SecretSantaError):
            ss.validate_players(players)


class TestTemplate(unittest.TestCase):
    def test_render_and_unknown_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_template(tmp)
            subject, template = ss.load_template(path)
            msg = ss.render_email(subject, template, "Alice", "Bob",
                                  {"event_name": "Party", "budget": "$50", "date": "2026-12-24"},
                                  "Secret Santa", "organiser@example.com", "alice@example.com")
            self.assertEqual(msg["Subject"], "Gift (Party)")
            self.assertEqual(msg["To"], "alice@example.com")
            self.assertIn("Alice", msg.get_content())
            self.assertIn("Bob", msg.get_content())
            self.assertIn("$50", msg.get_content())

            bad = make_template(tmp, body="Hi $giver, gift for $receiver and $unknown_key.\n")
            subject2, template2 = ss.load_template(bad)
            with self.assertRaises(ss.SecretSantaError):
                ss.render_email(subject2, template2, "Alice", "Bob",
                                {"budget": "$50"}, "Secret Santa", "organiser@example.com", "alice@example.com")

    def test_missing_subject_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_file(Path(tmp) / "message.txt", "No subject here\n")
            with self.assertRaises(ss.SecretSantaError):
                ss.load_template(path)


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_file(Path(tmp) / "config.ini", "[smtp]\nuser = me@example.com\n")
            cfg = ss.load_config(path)
            self.assertEqual(cfg["smtp"]["host"], "smtp.gmail.com")
            self.assertEqual(cfg["smtp"]["port"], 587)
            self.assertEqual(cfg["smtp"]["user"], "me@example.com")
            self.assertEqual(cfg["smtp"]["sender_name"], "Secret Santa")
            self.assertEqual(cfg["event"], {})

    def test_custom_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_config(tmp, port=465, event={"event_name": "X", "budget": "$10"})
            cfg = ss.load_config(path)
            self.assertEqual(cfg["smtp"]["port"], 465)
            self.assertEqual(cfg["smtp"]["host"], "smtp.example.com")
            self.assertEqual(cfg["event"]["budget"], "$10")

    def test_missing_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_file(Path(tmp) / "config.ini", "[smtp]\nhost = smtp.example.com\n")
            with self.assertRaises(ss.SecretSantaError):
                ss.load_config(path)


class TestDryRun(unittest.TestCase):
    def test_dry_run_writes_eml_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
            ]
            with mock.patch.object(ss, "SCRIPT_DIR", tmp_path):
                rc = ss.main(argv)
            self.assertEqual(rc, 0)
            outbox = tmp_path / "outbox"
            emls = list(outbox.glob("*.eml"))
            self.assertEqual(len(emls), 3)
            for eml in emls:
                raw = eml.read_text()
                self.assertIn("From: Secret Santa <organiser@example.com>", raw)
                self.assertIn("To: ", raw)
                self.assertIn("Subject: Gift (Party)", raw)


class TestSend(unittest.TestCase):
    def test_send_path_mocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
                "--send",
            ]
            with mock.patch.object(ss, "SCRIPT_DIR", tmp_path), \
                 mock.patch.dict("os.environ", {"SECRET_SANTA_SMTP_PASSWORD": "secret"}), \
                 mock.patch("smtplib.SMTP") as smtp_cls:
                smtp_instance = smtp_cls.return_value
                rc = ss.main(argv)
            self.assertEqual(rc, 0)
            smtp_cls.assert_called_once_with("smtp.example.com", 587)
            smtp_instance.starttls.assert_called_once()
            smtp_instance.login.assert_called_once_with("organiser@example.com", "secret")
            self.assertEqual(smtp_instance.send_message.call_count, 3)
            sent_messages = [c.args[0] for c in smtp_instance.send_message.call_args_list]
            for msg in sent_messages:
                self.assertEqual(msg["From"], "Secret Santa <organiser@example.com>")
                self.assertIn(msg["To"], {"alice@example.com", "bob@example.com", "carol@example.com"})
                self.assertEqual(msg["Subject"], "Gift (Party)")
            smtp_instance.quit.assert_called_once()

    def test_send_smtp_ssl_port_465(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp, port=465)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
                "--send",
            ]
            with mock.patch.object(ss, "SCRIPT_DIR", tmp_path), \
                 mock.patch.dict("os.environ", {"SECRET_SANTA_SMTP_PASSWORD": "secret"}), \
                 mock.patch("smtplib.SMTP_SSL") as smtp_cls:
                smtp_instance = smtp_cls.return_value
                rc = ss.main(argv)
            self.assertEqual(rc, 0)
            smtp_cls.assert_called_once_with("smtp.example.com", 465)
            smtp_instance.login.assert_called_once()
            self.assertEqual(smtp_instance.send_message.call_count, 3)


class TestResend(unittest.TestCase):
    def test_resend_one_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            assignments_file = tmp_path / "assignments-test.json"
            assignments_file.write_text(json.dumps({
                "created": "2026-11-24T10:00:00",
                "players": {"Alice": "alice@example.com", "Bob": "bob@example.com", "Carol": "carol@example.com"},
                "assignments": {"Alice": "Bob", "Bob": "Carol", "Carol": "Alice"},
            }), encoding="utf-8")
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--resend", "Alice",
                "--assignments", str(assignments_file),
            ]
            with mock.patch.object(ss, "SCRIPT_DIR", tmp_path), \
                 mock.patch.dict("os.environ", {"SECRET_SANTA_SMTP_PASSWORD": "secret"}), \
                 mock.patch("smtplib.SMTP") as smtp_cls:
                smtp_instance = smtp_cls.return_value
                rc = ss.main(argv)
            self.assertEqual(rc, 0)
            self.assertEqual(smtp_instance.send_message.call_count, 1)
            msg = smtp_instance.send_message.call_args.args[0]
            self.assertEqual(msg["To"], "alice@example.com")
            self.assertEqual(msg["From"], "Secret Santa <organiser@example.com>")


if __name__ == "__main__":
    unittest.main()


class TestPlayersCsvLoading(unittest.TestCase):
    def test_bom_and_semicolon_delimiter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "players.csv"
            path.write_bytes("\ufeffname;email;exclude\nAlice;alice@example.com;\nBob;bob@example.com;\nCarol;carol@example.com;\n".encode("utf-8"))
            players = ss.load_players(path)
            self.assertEqual([p.name for p in players], ["Alice", "Bob", "Carol"])

    def test_bom_comma_delimiter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "players.csv"
            path.write_bytes("\ufeffname,email,exclude\nAlice,alice@example.com,\nBob,bob@example.com,\nCarol,carol@example.com,\n".encode("utf-8"))
            players = ss.load_players(path)
            self.assertEqual([p.name for p in players], ["Alice", "Bob", "Carol"])


class TestConfigInterpolation(unittest.TestCase):
    def test_percent_sign_in_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_file(Path(tmp) / "config.ini", "[smtp]\nuser = me@example.com\n\n[event]\nbudget = 20%\n")
            cfg = ss.load_config(path)
            self.assertEqual(cfg["event"]["budget"], "20%")


class TestOutbox(unittest.TestCase):
    def test_stale_eml_files_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            outbox = Path(tmp) / "outbox"
            outbox.mkdir()
            (outbox / "old.eml").write_text("stale")
            (outbox / "keep.txt").write_text("keep")
            msg = ss.EmailMessage()
            msg.set_content("hi")
            ss.write_outbox([(msg, "Alice")], outbox)
            self.assertFalse((outbox / "old.eml").exists())
            self.assertTrue((outbox / "keep.txt").exists())
            self.assertTrue((outbox / "Alice.eml").exists())

    def test_filename_collision_appends_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            outbox = Path(tmp) / "outbox"
            msg = ss.EmailMessage()
            msg.set_content("hi")
            ss.write_outbox([(msg, "A B"), (msg, "A_B")], outbox)
            emls = sorted(p.name for p in outbox.glob("*.eml"))
            self.assertEqual(emls, ["A_B-2.eml", "A_B.eml"])


class TestSendFailure(unittest.TestCase):
    def test_partial_send_writes_assignments_and_hints_resend(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
                "--send",
            ]
            with mock.patch.dict("os.environ", {"SECRET_SANTA_SMTP_PASSWORD": "secret"}), \
                 mock.patch("smtplib.SMTP") as smtp_cls:
                smtp_instance = smtp_cls.return_value
                smtp_instance.send_message.side_effect = [None, smtplib.SMTPException("boom")]
                with mock.patch("sys.stderr") as stderr:
                    rc = ss.main(argv)
            self.assertEqual(rc, 1)
            assignments_files = list(tmp_path.glob("assignments-*.json"))
            self.assertEqual(len(assignments_files), 1)
            data = json.loads(assignments_files[0].read_text())
            self.assertEqual(set(data["assignments"]), {"Alice", "Bob", "Carol"})
            err_text = "".join(c.args[0] for c in stderr.write.call_args_list)
            self.assertIn("sent 1/3", err_text)
            self.assertIn(str(assignments_files[0]), err_text)
            self.assertIn("--resend", err_text)


class TestSendFailureListsUnsentGivers(unittest.TestCase):
    def test_unsent_givers_listed_alphabetically(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
                ("Dave", "dave@example.com", ""),
                ("Eve", "eve@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
                "--send",
            ]
            with mock.patch.dict("os.environ", {"SECRET_SANTA_SMTP_PASSWORD": "secret"}), \
                 mock.patch("smtplib.SMTP") as smtp_cls:
                smtp_instance = smtp_cls.return_value
                sent = []

                def fake_send(msg):
                    if len(sent) == 2:
                        raise smtplib.SMTPException("boom")
                    sent.append(msg)

                smtp_instance.send_message.side_effect = fake_send
                with mock.patch("sys.stderr") as stderr:
                    rc = ss.main(argv)
            self.assertEqual(rc, 1)
            sent_tos = [m["To"] for m in sent]
            name_by_email = {
                "alice@example.com": "Alice",
                "bob@example.com": "Bob",
                "carol@example.com": "Carol",
                "dave@example.com": "Dave",
                "eve@example.com": "Eve",
            }
            unsent_names = sorted(n for e, n in name_by_email.items() if e not in sent_tos)
            self.assertEqual(len(unsent_names), 3)
            assignments_files = list(tmp_path.glob("assignments-*.json"))
            self.assertEqual(len(assignments_files), 1)
            err_text = "".join(c.args[0] for c in stderr.write.call_args_list)
            self.assertIn("sent 2/5", err_text)
            positions = [err_text.find(f'"{n}"') for n in unsent_names]
            self.assertTrue(all(p != -1 for p in positions))
            self.assertEqual(positions, sorted(positions))
            self.assertIn("python3 secret_santa.py --resend", err_text)
            self.assertIn(f"--assignments {assignments_files[0]}", err_text)


class TestPreviewResendNoPlayers(unittest.TestCase):
    def test_preview_without_players_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(tmp_path / "nonexistent.csv"),
                "--config", str(config),
                "--template", str(template),
                "--preview",
            ]
            with mock.patch("sys.stdout") as stdout:
                rc = ss.main(argv)
            self.assertEqual(rc, 0)
            self.assertIn("Alice", "".join(c.args[0] for c in stdout.write.call_args_list))

    def test_resend_without_players_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config = make_config(tmp)
            template = make_template(tmp)
            assignments_file = tmp_path / "assignments-test.json"
            assignments_file.write_text(json.dumps({
                "created": "2026-11-24T10:00:00",
                "players": {"Alice": "alice@example.com", "Bob": "bob@example.com"},
                "assignments": {"Alice": "Bob", "Bob": "Alice"},
            }), encoding="utf-8")
            argv = [
                "--players", str(tmp_path / "nonexistent.csv"),
                "--config", str(config),
                "--template", str(template),
                "--resend", "Alice",
                "--assignments", str(assignments_file),
            ]
            with mock.patch.dict("os.environ", {"SECRET_SANTA_SMTP_PASSWORD": "secret"}), \
                 mock.patch("smtplib.SMTP") as smtp_cls:
                rc = ss.main(argv)
            self.assertEqual(rc, 0)
            self.assertEqual(smtp_cls.return_value.send_message.call_count, 1)


class TestGetpassFailures(unittest.TestCase):
    def test_eof_error_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
                "--send",
            ]
            with mock.patch.dict("os.environ", {}, clear=True), \
                 mock.patch("getpass.getpass", side_effect=EOFError), \
                 mock.patch("sys.stderr") as stderr:
                rc = ss.main(argv)
            self.assertEqual(rc, 1)
            self.assertIn("password", "".join(c.args[0] for c in stderr.write.call_args_list).lower())

    def test_empty_password_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            players_csv = make_players_csv(tmp, [
                ("Alice", "alice@example.com", ""),
                ("Bob", "bob@example.com", ""),
                ("Carol", "carol@example.com", ""),
            ])
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(players_csv),
                "--config", str(config),
                "--template", str(template),
                "--seed", "1",
                "--send",
            ]
            with mock.patch.dict("os.environ", {}, clear=True), \
                 mock.patch("getpass.getpass", return_value=""), \
                 mock.patch("sys.stderr") as stderr:
                rc = ss.main(argv)
            self.assertEqual(rc, 1)
            self.assertIn("Empty password", "".join(c.args[0] for c in stderr.write.call_args_list))

    def test_keyboard_interrupt_exits_130(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            config = make_config(tmp)
            template = make_template(tmp)
            argv = [
                "--players", str(tmp_path / "nonexistent.csv"),
                "--config", str(config),
                "--template", str(template),
                "--preview",
            ]
            with mock.patch("sys.stdout"), \
                 mock.patch("secret_santa.load_template", side_effect=KeyboardInterrupt), \
                 mock.patch("sys.stderr") as stderr:
                rc = ss.main(argv)
            self.assertEqual(rc, 130)


class TestInvalidPlaceholder(unittest.TestCase):
    def test_lone_dollar_sign(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_template(tmp, body="Hi $giver, gift for $receiver and $.\n")
            subject, template = ss.load_template(path)
            with self.assertRaises(ss.SecretSantaError):
                ss.render_email(subject, template, "Alice", "Bob",
                                {"budget": "$50"}, "Secret Santa", "organiser@example.com", "alice@example.com")

    def test_double_dollar_sign_is_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_template(tmp, body="Cost: $$50 for $giver.\n")
            subject, template = ss.load_template(path)
            msg = ss.render_email(subject, template, "Alice", "Bob",
                                  {"budget": "$50", "event_name": "Party"}, "Secret Santa", "organiser@example.com", "alice@example.com")
            self.assertIn("$50", msg.get_content())
