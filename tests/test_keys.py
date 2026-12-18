
import fcntl
import os
import pty
import select
import signal
import struct
import sys
import tempfile
import termios
import time

CTRL_A = b"\x01"
CTRL_C = b"\x03"
CTRL_F = b"\x06"
CTRL_K = b"\x0b"
CTRL_W = b"\x17"
CTRL_X = b"\x18"
ENTER = b"\r"
SAVE = b"\x18\x13"
FIND_FILE = b"\x18\x06"
WRITE_FILE = b"\x18\x17"
HOME = b"\x1b[H"
END = b"\x1b[F"
CTRL_BACKSPACE = b"\x08"
OPTION_BACKSPACE = b"\x1b\x7f"
CTRL_DELETE = b"\x1b[3;5~"
OPTION_SHIFT_DOWN = b"\x1b[1;4B"


def session(binary, args, cwd, steps, settle=0.3):
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        env = dict(os.environ, TERM="xterm-256color", LANG="C.UTF-8", HOME=cwd)
        os.execve(binary, [binary] + args, env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    out = bytearray()

    def pump(seconds):
        end = time.time() + seconds
        while time.time() < end:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                out.extend(data)

    pump(0.8)
    for step in steps:
        os.write(fd, step)
        pump(settle)
    pump(settle)
    alive = os.waitpid(pid, os.WNOHANG)[0] == 0
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    return bytes(out), alive


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    binary = os.path.abspath(sys.argv[1])
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  (" + detail + ")"))

    def edit_case(name, start, keys, expected):
        d = tempfile.mkdtemp()
        write(os.path.join(d, "t.txt"), start)
        session(binary, ["t.txt"], d, keys + [SAVE])
        got = read(os.path.join(d, "t.txt"))
        check(name, got == expected, "got %r, want %r" % (got, expected))

    d = tempfile.mkdtemp()
    session(binary, ["note.txt"], d, [b"hi", SAVE])
    got = read(os.path.join(d, "note.txt")) if os.path.exists(os.path.join(d, "note.txt")) else None
    check("type and save a new file", got == "hi\n", "got %r" % got)

    edit_case("Ctrl+Backspace deletes a word", "hello world", [END, CTRL_BACKSPACE], "hello \n")
    edit_case("Ctrl+Backspace twice", "one two three", [END, CTRL_BACKSPACE, CTRL_BACKSPACE], "one \n")
    edit_case("Option+Backspace deletes a word", "hello world", [END, OPTION_BACKSPACE], "hello \n")
    edit_case("Ctrl+Delete deletes the next word", "hello world", [HOME, CTRL_DELETE], "world\n")
    edit_case("Backspace deletes one character", "abc", [END, b"\x7f"], "ab\n")

    edit_case("C-w deletes the word before the cursor when nothing is selected", "hello world", [END, b"\x17"], "hello \n")
    edit_case("C-w cuts the selection", "hello world", [HOME, b"\x18 "] + [b"\x1b[C"] * 5 + [b"\x17"], " world\n")

    edit_case("Backspace deletes the selection made with C-x SPC", "hello world", [b"\x18 "] + [b"\x1b[C"] * 5 + [b"\x7f"], " world\n")
    edit_case("C-x SPC starts a selection (macOS set-mark key)", "hello world", [b"\x18 "] + [b"\x1b[C"] * 5 + [b"\x7f"], " world\n")
    edit_case("Backspace deletes a selection across lines", "l1\nl2\nl3", [b"\x18 ", b"\x0e", b"\x0e", b"\x7f"], "l3\n")

    edit_case("C-x g goes to a line number", "l1\nl2\nl3", [b"\x18g", b"3", ENTER, b"Z"], "l1\nl2\nZl3\n")
    edit_case("C-x C-d duplicates the line", "l1\nl2", [b"\x18\x04"], "l1\nl1\nl2\n")

    edit_case("C-x C-k deletes the current line", "l1\nl2\nl3", [b"\x0e", b"\x18\x0b"], "l1\nl3\n")
    edit_case("C-x C-k deletes the last line", "l1\nl2", [b"\x0e", b"\x18\x0b"], "l1\n")
    edit_case("C-x C-k deletes every selected line", "l1\nl2\nl3\nl4", [b"\x0e", b"\x18 ", b"\x0e", b"\x0e", b"\x18\x0b"], "l1\nl4\n")
    edit_case("C-x C-k keeps the cursor column", "abcdef\nghijkl", [b"\x1b[C"] * 3 + [b"\x18\x0b", b"Z"], "ghiZjkl\n")

    edit_case("C-c d duplicates the line", "l1\nl2", [HOME, CTRL_C, b"d"], "l1\nl1\nl2\n")
    edit_case("Option+Right moves forward a word", "hello world", [HOME, b"\x1bf", b"X"], "hello Xworld\n")
    edit_case("Option+Shift+Right selects a word", "hello world", [HOME, b"\x1b[1;4C", b"\x7f"], "world\n")
    edit_case("Option+Shift+Left selects a word", "hello world", [END, b"\x1b[1;4D", b"\x7f"], "hello \n")
    edit_case("Ctrl+Right no longer moves the cursor", "hello world", [HOME, b"\x1b[1;5C", b"X"], "Xhello world\n")
    edit_case("Option+Shift+Down duplicates the line", "l1\nl2", [HOME, OPTION_SHIFT_DOWN], "l1\nl1\nl2\n")

    d = tempfile.mkdtemp()
    write(os.path.join(d, "t.txt"), "x\n")
    out, _ = session(binary, ["t.txt"], d, [b"\x03h"])
    check("C-c h shows the quick reference", b"quick reference" in out)

    d = tempfile.mkdtemp()
    session(binary, ["tests/folder/sub/new.txt"], d, [b"hello", SAVE])
    path = os.path.join(d, "tests", "folder", "sub", "new.txt")
    check("save creates missing folders", os.path.isfile(path) and read(path) == "hello\n")

    d = tempfile.mkdtemp()
    write(os.path.join(d, "t.txt"), "x\n")
    session(binary, ["t.txt"], d, [WRITE_FILE, CTRL_A, CTRL_K, b"sub/deeper/out.txt", ENTER])
    check("write-file creates missing folders", os.path.isfile(os.path.join(d, "sub", "deeper", "out.txt")))

    d = tempfile.mkdtemp()
    session(binary, [], d, [FIND_FILE, b"made/deeper/", ENTER])
    check("find-file with trailing / creates the folder", os.path.isdir(os.path.join(d, "made", "deeper")))

    d = tempfile.mkdtemp()
    write(os.path.join(d, "blocker"), "a regular file\n")
    write(os.path.join(d, "t.txt"), "x\n")
    _, alive = session(binary, ["t.txt"], d, [WRITE_FILE, CTRL_A, CTRL_K, b"blocker/x.txt", ENTER])
    check("saving under a file reports an error and does not crash",
          alive and not os.path.exists(os.path.join(d, "blocker", "x.txt")))

    passed = sum(results)
    print("\n%d of %d tests passed" % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
