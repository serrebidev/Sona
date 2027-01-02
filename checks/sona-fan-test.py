# checks/sona-fan-test.py: Sona Fan with Linda, on a whole Sona, in a virtual
# machine nobody sees.
#
# The machine has a made-up MSI laptop in it, or a made-up desktop computer
# without a battery, but with a water cooling: kernel modules with the files
# of the real drivers. Linda writes down what it says, and the keys are typed
# as a person types them. COMPUTER (from flake.nix) says which of the two.
# By hand:
#
#     env -u DISPLAY -u WAYLAND_DISPLAY nix build -L .#sona-fan-laptop-test
#     (or .#sona-fan-desktop-test)
#
# What the sound card plays at the main places is kept in this build's result
# (1-opens.wav and so on), so that it can be turned back into text: heard() in
# secure-boot/machine.py does that.

import array
import os
import re
import time
import wave

LOG = "/home/sona/.local/state/linda/nvda.log"
BOOST = "/sys/devices/platform/msi-ec/cooler_boost"
HEARD = 0.002           # a recording with speech in it measures far above this; silence is zero
RESULTS = []


def person(command):
    return "sona-test-as " + "'" + command.replace("'", "'\\''") + "'"


def run(command, timeout=60):
    return machine.succeed(person(command), timeout=timeout)


def background(command):
    machine.execute(person(command) + " >/dev/null 2>&1 &")


def mark():
    out = machine.succeed(f"stat -c %s {LOG} 2>/dev/null || echo 0").strip()
    return int(out or 0)


def key(*keys):
    """Types them. Returns the place in Linda's log from before."""
    since = mark()
    for k in keys:
        run(f"xdotool key --clearmodifiers {k}")
        time.sleep(0.4)
    return since


def spoken(since):
    text = machine.succeed(f"tail -c +{since + 1} {LOG} 2>/dev/null || true")
    said = []
    for line in text.splitlines():
        if line.startswith("Speaking ["):
            said.extend(re.findall(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"", line))
    return " | ".join(a or b for a, b in said)


def said(since, *words, timeout=15):
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        text = spoken(since)
        if text and all(w.lower() in text.lower() for w in words):
            time.sleep(0.7)
            return spoken(since)
        time.sleep(0.4)
    missing = [w for w in words if w.lower() not in text.lower()]
    raise AssertionError(f"Linda did not say {missing or 'anything'}; it said: {text or 'nothing'}")


def recorded(name, seconds, do):
    """DO, with what is to be heard from now until SECONDS after it in the file NAME.wav."""
    path = os.path.join(str(machine.out_dir), name + ".wav")
    machine.send_monitor_command(f"wavcapture {path} nowhere 44100 16 2")
    try:
        text = do()
        time.sleep(seconds)
    finally:
        machine.send_monitor_command("stopcapture 0")
    time.sleep(1)
    with wave.open(path, "rb") as w:
        samples = array.array("h", w.readframes(w.getnframes()))
    loud = (sum(s * s for s in samples) / max(1, len(samples))) ** 0.5 / 32768
    print(f"{name}.wav: {loud:.5f} ({len(samples) // 88200} seconds)")
    assert loud > HEARD, f"Linda wrote it down, but nothing was to be heard: {text}"
    return text


def no_word_of(text, *words):
    found = [w for w in words if w in text.lower()]
    assert not found, f"Linda said {found}: {text}"
    return text


def heat(degrees, driver="msi_ec"):
    """The laptop is made up so that its degrees are percent as well."""
    machine.succeed(f"echo {degrees} > /sys/module/{driver}/parameters/heat")


def fan(wanted, seconds=20):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if machine.succeed(f"cat {BOOST}").strip() == wanted:
            return
        time.sleep(0.3)
    raise AssertionError(f"the fan is not {wanted}")


def check(name, fn):
    print(f"=== {name}", flush=True)
    try:
        detail = fn()
        RESULTS.append((name, True, detail or ""))
        print(f"PASS {name}: {detail or ''}", flush=True)
    except Exception as e:  # noqa: BLE001
        shot = f"fail-{len(RESULTS):02d}"
        try:
            machine.screenshot(shot)
        except Exception:  # noqa: BLE001
            pass
        RESULTS.append((name, False, f"{e} [picture {shot}.png]"))
        print(f"FAIL {name}: {e}", flush=True)


start_all()
machine.wait_for_unit("multi-user.target")
machine.wait_for_x()
machine.wait_until_succeeds("pgrep -u sona -f 'bin/[.]?sona-session'", timeout=180)
machine.wait_until_succeeds(person("linda -k"), timeout=240)
machine.wait_for_file("/home/sona/.Xauthority")
machine.succeed("xauth merge /home/sona/.Xauthority")
machine.wait_for_window("Sona tour", timeout=240)
time.sleep(12)
key("Escape")
time.sleep(3)
background("linda --debug-logging")
machine.wait_until_succeeds(f"grep -q 'Speaking \\[' {LOG}", timeout=120)
time.sleep(5)


def opened(name, *words):
    since = mark()
    # From the person's own session, as from the menu: else the fan would need a password.
    run("systemd-run --user --collect --setenv=DISPLAY=:0 $(command -v sona-fan)")
    machine.wait_for_window("^Sona Fan$", timeout=60)
    text = said(since, "Sona Fan", *words)
    machine.screenshot(name)
    return no_word_of(text, "progress", " bar", "label", "unknown", "drawing")


def opens():
    heat(94)
    return recorded("1-opens", 8, lambda: opened("sona-fan-laptop", "Your computer is very hot", "94 percent, 201 degrees Fahrenheit"))


def tab_through():
    heard = []
    for words in (("Fan speed: 3,600 turns a minute",), ("Automatic", "radio button", "1 of 3"), ("Cool down now", "button"),
                  ("Battery level",), ("Battery health",), ("More temperatures",), ("Settings", "button"), ("Help", "button"), ("Your computer is",)):
        if words[0].startswith("Battery") and not battery:
            continue
        heard.append(said(key("Tab"), *words, timeout=8))
    return no_word_of(" / ".join(heard), "progress", " bar", "label", "unknown", "drawing")


battery = machine.execute("ls /sys/class/power_supply | grep -q BAT")[0] == 0


def silence():
    since = mark()
    for percent in (92, 90, 88, 86):
        heat(percent)
        time.sleep(2.2)
    text = spoken(since)
    assert not text, f"Linda said: {text}"
    return "nothing was said while the temperature changed four times"


def now():
    one = said(key("space"), "Your computer is hot. Temperature: 86 percent")
    return one + " / " + recorded("2-f5", 14, lambda: said(key("F5"), "86 percent", "Fan speed", "3,600 turns a minute"))


def full_speed():
    text = said(key("alt+u"), "Full speed")
    fan("on")
    return no_word_of(text, "temperature")          # what it leaves is not said again


def automatic():
    text = said(key("alt+a"), "Automatic")
    fan("off")
    return text


def cool_down():
    since = key("alt+c")
    one = said(since, "Full speed until the computer is cool")
    fan("on")
    heat(55)
    two = said(since, "The computer is cool: 55 percent. The fan is on automatic again.", timeout=25)
    fan("off")
    return one + " / " + two


def too_hot():
    since = mark()
    heat(97)
    one = recorded("3-too-hot", 7, lambda: said(since, "The computer is too hot: 97 percent. The fan goes to full speed.", timeout=25))
    fan("on")
    since = mark()
    heat(60)
    return one + " / " + said(since, "The computer is cooler again: 60 percent", timeout=15)


def more():
    since = key("alt+m")
    one = said(since, "More temperatures", "expanded")
    time.sleep(1)
    return no_word_of(one + " / " + said(key("Tab"), "Processor: 60 percent", "warm"), "progress", " bar", "label")


def settings():
    one = said(key("alt+s"), "Settings of Sona Fan", "Fahrenheit")
    two = said(key("Tab"), "Size of the letters in percent", "100")
    three = said(key("Tab"), "Tell me when the computer gets too hot", "check")
    key("Escape")
    return " / ".join((one, two, three))


def help_text():
    text = said(key("F1"), "Help for Sona Fan")
    text += " / " + said(key("Down"), "Sona Fan" if "Sona Fan shows" not in text else "battery", timeout=8)
    key("Escape")
    return no_word_of(text, "unknown")


def elsewhere():
    background("sona-terminal --title Elsewhere || mate-terminal --title Elsewhere || xterm -T Elsewhere")
    machine.wait_for_window("Elsewhere", timeout=60)
    time.sleep(3)
    since = mark()
    heat(98)
    text = said(since, "The computer is too hot: 98 percent", timeout=25)
    heat(60)
    time.sleep(4)
    return text


# ----- a desktop computer: no battery, a wireless mouse that has one, three fans on the board, one on the
# graphics card, and a water cooling -----

def degrees(celsius):
    heat(celsius, "made_up_desktop")


def tank(percent):
    machine.succeed(f"echo {5 * percent} > /sys/module/made_up_desktop/parameters/filled")


def water_without_a_window():
    """Sona Fan was never opened: the program that starts with the desktop says it."""
    running = machine.succeed("pgrep -u sona -af -- '--watch-water'").strip()
    assert len(running.splitlines()) == 1, running
    background("sona-terminal --title Elsewhere || mate-terminal --title Elsewhere || xterm -T Elsewhere")
    machine.wait_for_window("Elsewhere", timeout=60)
    time.sleep(3)
    since = mark()
    tank(20)
    one = recorded("1-water-is-low", 9, lambda: said(
        since, "The cooling water is low: 20 percent. The water tank of the computer should be refilled soon.", timeout=40))
    since = mark()
    tank(15)
    two = said(since, "The cooling water is low: 15 percent", timeout=40)
    return one + " / " + two


def water_is_critical():
    degrees(61)
    since = mark()
    tank(1)
    recorded("2-water-is-critical", 14, lambda: said(
        since, "The water level is critical: 1 percent", "The water tank of the computer needs to be refilled before the computer overheats",
        "The temperature of the computer is 64 percent, 142 degrees Fahrenheit", "OK", timeout=55))
    machine.wait_for_window("^Sona Fan$", timeout=10)
    machine.screenshot("sona-fan-water")
    text = spoken(since)            # no notification came after it
    assert text.count("is critical") == 1, f"said more than once: {text}"
    key("Return")
    machine.wait_until_fails(person("xdotool search --onlyvisible --name '^Sona Fan$'"), timeout=20)
    tank(64)
    time.sleep(12)
    return text


def water_with_the_window():
    since = mark()
    tank(10)
    one = said(since, "The cooling water is low: 10 percent", timeout=40)
    since = key("F5")
    two = said(since, "Water level: 10 percent. Low. The tank should be refilled soon.")
    tank(64)
    return one + " / " + two


def desktop_opens():
    degrees(61)
    return opened("sona-fan-desktop", "Your computer is warm", "64 percent, 142 degrees Fahrenheit")


def desktop_tab():
    heard = []
    for words in (("Fan speed: 950 turns a minute. 2 more fans: 780 to 840.",), ("Automatic", "radio button", "1 of 4"),
                  ("My own speed in percent", "slider", "60"), ("Cool down now", "button"), ("Water level: 64 percent. Enough.",),
                  ("More temperatures",), ("Settings", "button"), ("Help", "button"), ("Your computer is",)):
        heard.append(said(key("Tab"), *words, timeout=8))
    return no_word_of(" / ".join(heard), "battery", "progress", " bar", "label", "unknown", "drawing")


def board(enable, speed="", seconds=20):
    """Waits until the main board was told so, for its first fan: pwm1_enable and pwm1."""
    deadline = time.time() + seconds
    told = []
    while time.time() < deadline:
        told = machine.succeed("cd $(dirname $(grep -lx nct6798 /sys/class/hwmon/hwmon*/name)); cat pwm1_enable pwm1").split()
        if told[0] == enable and speed in ("", told[1]):
            return
        time.sleep(0.3)
    raise AssertionError(f"the board was told {told}, not {enable} {speed}")


def desktop_own_speed():
    heard = [said(key("alt+o"), "My own speed", "radio button", "checked")]
    board("1", "153")
    heard.append(said(key("Tab"), "My own speed in percent", "slider", "60"))
    heard.append(said(key("Right"), "65"))
    board("1", "166")
    heard.append(said(key("Right"), "70"))
    board("1", "178")
    return no_word_of(" / ".join(heard), "progress", "unknown", "60%", "65%")      # each number once


def desktop_modes():
    heard = [said(key("alt+u"), "Full speed")]
    board("1", "255")
    heard.append(said(key("alt+a"), "Automatic"))
    board("5")
    return " / ".join(heard)


def desktop_silence():
    since = mark()
    for celsius in (64, 68, 72, 76):
        degrees(celsius)
        time.sleep(2.2)
    text = spoken(since)
    assert not text, f"Linda said: {text}"
    return "nothing was said while the temperature changed four times"


def desktop_now():
    text = recorded("3-f5", 16, lambda: said(key("F5"), "Your computer is hot. Temperature: 80 percent, 169 degrees Fahrenheit", "Fan speed: "))
    no_word_of(text, " 0 turns")                    # not the graphics card, which stands still
    return no_word_of(text, "battery")


def desktop_too_hot():
    since = mark()
    degrees(93)
    one = said(since, "The computer is too hot: 98 percent. The fan goes to full speed.", timeout=25)
    board("1", "255")
    since = mark()
    degrees(60)
    return one + " / " + said(since, "The computer is cooler again: 63 percent", timeout=20)


def desktop_more():
    heard = [said(key("alt+m"), "More temperatures", "expanded")]
    time.sleep(1)
    for words in ("Processor: 63 percent, 140 degrees Fahrenheit, warm", "Graphics chip: 52 percent", "Main board: 34 percent"):
        heard.append(said(key("Tab"), words))
    no_word_of(heard[0], "your computer is")        # what the keyboard left is not said again
    return no_word_of(" / ".join(heard), "battery", "mouse", "progress", " bar", "label")


def desktop_looks_for_its_fans():
    """As on most real ones: the main board shows nothing before its driver is loaded. Here
    "nct6775" loads the made-up board (flake.nix)."""
    machine.succeed("rmmod made-up-desktop")
    time.sleep(6)
    heard = []

    def look(picture):
        heard.append(said(key("alt+n"), "Look for the fans of this computer?", "so save your work first", "password of an administrator",
                          "Not now", "button"))
        machine.screenshot(picture)
        heard.append(said(key("alt+l"), "Administrator password needed", "Sona Fan loads the drivers of main boards", timeout=30))
        machine.wait_for_window("^Administrator password needed$", timeout=20)
        time.sleep(2)                               # the field takes typing when the system has asked for the password
    look("sona-fan-look")
    machine.screenshot("sona-fan-password")
    heard.append(said(key("Escape"), "Sona Fan did not look for the fans. That takes the password of an administrator."))
    assert "made_up_desktop" not in machine.succeed("lsmod"), "a driver was loaded without the password"
    key("Return")                                   # closes that message
    time.sleep(1)
    look("sona-fan-look-again")
    since = mark()
    run("xdotool type --delay 80 sona")
    key("Return")
    heard.append(said(since, "Looking for the fans", "Sona Fan found the fans of this computer. Now you can choose how they turn.", timeout=40))
    board("5")
    heard.append(said(key("alt+u"), "Full speed"))
    board("1", "255")
    key("alt+a")
    board("5")
    return no_word_of(" / ".join(heard), "progress", "unknown")


if COMPUTER == "laptop":
    check("Sona Fan opens, and Linda says how hot the computer is", opens)
    check("Tab goes to each reading and button, and no bar is mentioned", tab_through)
    check("Linda is silent while the numbers change", silence)
    check("Space and F5 say it as it is now", now)
    check("Alt+U: full speed", full_speed)
    check("Alt+A: automatic", automatic)
    check("Alt+C cools down, and Linda says when it is done", cool_down)
    check("Linda says when the computer is too hot, and when that is over", too_hot)
    check("More temperatures", more)
    check("The settings", settings)
    check("The help", help_text)
    check("In another window, the warning comes too", elsewhere)

if COMPUTER == "desktop":
    check("Water: without a window, Linda says that it is low", water_without_a_window)
    check("Water: when it is critical, a message comes to the front, and Linda reads all of it", water_is_critical)
    check("Desktop: Sona Fan opens, and Linda says how hot the computer is", desktop_opens)
    check("Desktop: Tab goes to everything, and there is no word about a battery", desktop_tab)
    check("Desktop: my own speed, with the slider", desktop_own_speed)
    check("Desktop: full speed, and automatic again", desktop_modes)
    check("Desktop: Linda is silent while the numbers change", desktop_silence)
    check("Desktop: F5 says it as it is now", desktop_now)
    check("Desktop: Linda says when the computer is too hot, and when that is over", desktop_too_hot)
    check("Desktop: more temperatures, but not the battery of the mouse", desktop_more)
    check("Water: with the window, Linda says it once, and F5 tells the level", water_with_the_window)
    check("Desktop: fans that are not seen are found when somebody wants it", desktop_looks_for_its_fans)

machine.copy_from_machine(LOG)
failed = [r for r in RESULTS if not r[1]]
print("\n\n===== Sona Fan: results =====", flush=True)
for name, passed, detail in RESULTS:
    print(f"{'PASS' if passed else 'FAIL'}: {name}\n      {detail[:900]}", flush=True)
print(f"{len(RESULTS) - len(failed)} passed, {len(failed)} failed.", flush=True)
assert not failed, f"{len(failed)} checks failed: " + "; ".join(n for n, _, _ in failed)
