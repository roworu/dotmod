import sys

from dotmod import ui


def test_tilde(home):
    assert ui.tilde(home / "a") == "~/a" and ui.tilde(home) == "~" and ui.tilde("/etc/x") == "/etc/x"
    assert ui.tilde(f"{home}x/y") == f"{home}x/y"


def test_paint(monkeypatch):
    assert ui.paint("x", "red") == "x"  # not a tty
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.delenv("TERM", raising=False)
    assert ui.paint("x", "red") == "\033[31mx\033[0m"
    monkeypatch.setenv("TERM", "dumb")
    assert ui.paint("x", "red") == "x"
    monkeypatch.delenv("TERM")
    monkeypatch.setenv("NO_COLOR", "1")
    assert ui.paint("x", "red") == "x"


def test_lines(capsys):
    ui.head("Files", "2 to change")
    ui.row("+", "~/.a", "green", "render", indent=4)
    ui.ok("done")
    ui.warn("careful")
    ui.fail("broke")
    ui.info("waiting")
    assert capsys.readouterr().out == ("Files  2 to change\n    + ~/.a  render\n✓ done\n! careful\n✗ broke\n"
                                       "› waiting\n")
