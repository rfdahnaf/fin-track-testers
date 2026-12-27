"""Drives Fin Track on one virtual phone the way a person would, with made-up amounts only."""
import json, os, re, subprocess, sys, time
import xml.etree.ElementTree as E

APP, OLD = "com.fintrack.app", "com.fintrack.quickadd"
os.makedirs("out", exist_ok=True)
results, shots = [], 0


def adb(*a, t=60, raw=False):
    try:
        r = subprocess.run(["adb", *a], capture_output=True, timeout=t)
    except subprocess.TimeoutExpired:
        return b"" if raw else "TIMEOUT"
    return r.stdout if raw else (r.stdout + r.stderr).decode("utf8", "replace")


def sh(c, t=60):
    return adb("shell", c, t=t)


def shot(name):
    global shots
    shots += 1
    open(f"out/{shots:02d}-{name}.png", "wb").write(adb("exec-out", "screencap", "-p", raw=True))


def nodes():
    # Emptied first, so a failed look never returns the screen before.
    sh("echo > /sdcard/u.xml; uiautomator dump /sdcard/u.xml", 40)
    x = adb("exec-out", "cat", "/sdcard/u.xml", raw=True).decode("utf8", "replace")
    try:
        root = E.fromstring(x.strip())
    except E.ParseError:
        return []
    out = []

    def walk(n, around):
        b = list(map(int, re.findall(r"-?\d+", n.get("bounds") or "0 0 0 0")))
        # Some Android versions cut this list off above the bottom of the screen. The label's button is still there.
        if b[2] <= b[0] and around:
            b = around
        out.append((n.get("text") or "", n.get("content-desc") or "", b))
        for c in n:
            walk(c, b if n.get("clickable") == "true" and b[2] > b[0] and b[3] > b[1] else None)

    for n in root:
        walk(n, None)
    return out


def find(what, exact=False, wait=15):
    end = time.time() + wait
    while True:
        for text, desc, b in nodes():
            if b[2] > b[0] and b[3] > b[1] and any((s == what) if exact else (what in s) for s in (text, desc)):
                return b
        if time.time() > end:
            return None


def tap(what, exact=False, wait=15):
    b = find(what, exact, wait)
    if not b:
        raise AssertionError(f"'{what}' is not on the screen")
    sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(.6)


def top():
    d = sh("dumpsys activity activities")
    m = re.findall(r"(?:topResumedActivity|mResumedActivity|ResumedActivity)[=:]\s*ActivityRecord\{\S+ \S+ (\S+)", d)
    return m[0] if m else "?"


popups = []


def focus():
    """The window that gets taps and keys. A screen can be in front a moment before it does."""
    f = " ".join(re.findall(r"mCurrentFocus=(.*)", sh("dumpsys window")))
    if "Not Responding" in f and APP not in f:
        # The virtual phone itself is too slow. The app's own freezes are left alone, and found at the end.
        popups.append(f.strip())
        b = find("Wait", exact=True, wait=3)
        if b:
            sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
            time.sleep(1)
    return f


def at(name, wait=15):
    end = time.time() + wait
    while time.time() < end:
        if name in top() and name in focus():
            time.sleep(.5)
            return
        time.sleep(.3)
    raise AssertionError(f"expected {name}, but {top()} is in front and {focus()} has the focus")


def home():
    sh("input keyevent HOME")
    time.sleep(1.5)


def back():
    sh("input keyevent BACK")
    time.sleep(.8)


def press_button():
    """What a phone's button sends: a plain start, by the system, without the place of an icon."""
    sh(f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {APP}/.MainActivity "
       "--es android.intent.extra.REFERRER_NAME android-app://android")


def size():
    """Width and height as the phone is held now."""
    m = re.search(r"cur=(\d+)x(\d+)", sh("dumpsys window displays"))
    return int(m[1]), int(m[2])


def tap_icon():
    """A real tap on the real home screen's app list."""
    home()
    w, h = size()
    b = None
    for start, end, ms in ((.85, .15, 250), (.97, .3, 150), (.75, .35, 300), (.6, .1, 250), (.85, .15, 250), (.75, .35, 300)):
        sh(f"input swipe {w // 2} {int(h * start)} {w // 2} {int(h * end)} {ms}")
        time.sleep(2)
        b = find("Fin Track", exact=True, wait=3)
        if b:
            break
        home()
    if not b:
        raise AssertionError("no Fin Track icon in the app list")
    sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(1)


def spend(amount, account="Cash", category="Food"):
    for d in amount:
        tap(d, exact=True)
    shown = [t for t, _, _ in nodes() if t.startswith("৳")]
    assert "৳" + amount in shown, f"typed {amount}, but the panel shows {shown}"
    tap("Next")
    assert find("Paid from?"), "no account step"
    tap(account)
    assert find("What was it for?"), "no category step"
    tap(category)
    # It also closes by itself, so on a slow phone it may be gone by now. What was saved is checked in History.
    b = find("Done", exact=True, wait=2)
    assert b or "QuickAddActivity" not in top(), "no Saved panel, and the panel is still open"
    if b:
        sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")
    time.sleep(1.5)


def step(name, needed=True):
    def run(f):
        print("::group::" + name, flush=True)
        try:
            note, ok = f(), True
        except Exception as e:
            note, ok = f"{type(e).__name__}: {e}", False
        shot(("ok-" if ok else "FAIL-") + re.sub(r"\W+", "-", name.lower())[:50])
        if not ok:
            open(f"out/{shots:02d}-screen.txt", "w").write(top() + "\n" + "\n".join(map(str, nodes())))
        results.append(dict(name=name, ok=ok, needed=needed, note=note or ""))
        print("\n::endgroup::\n" + ("PASS " if ok else "FAIL ") + name, note or "", flush=True)
    return run


sh("settings put global hide_error_dialogs 1; settings put system screen_off_timeout 1800000; svc power stayon true; input keyevent 82")
if os.environ.get("FONT"):
    sh("settings put system font_scale " + os.environ["FONT"])
if os.environ.get("DARK"):
    sh("cmd uimode night yes")
adb("logcat", "-c")


@step("Version 0.10.0 installs and saves an expense")
def _():
    for f in ("1-Fin-Track.apk", "2-Quick-Add.apk"):
        r = adb("install", "old/" + f, t=180)
        assert "Success" in r, r
    sh(f"am start -n {APP}/.MainActivity")
    at("MainActivity", wait=60)
    assert find("Skip", wait=40), "no guide"
    # Only setting up: right after starting, a slow virtual phone can miss a tap.
    for _ in range(5):
        if not find("Skip", wait=1):
            break
        tap("Skip")
        time.sleep(1)
    sh(f"am start -n {OLD}/.OpenPanelActivity")
    at("QuickAddActivity")
    spend("73")


@step("The single app installs over it")
def _():
    r = adb("install", "-r", "phone-tests/fin-track-new.apk", t=180)
    assert "Success" in r, r
    v = sh(f"dumpsys package {APP} | grep versionName")
    assert "0.12.0" in v, v


@step("The old Quick Add app still opens the panel")
def _():
    home()
    sh(f"am start -n {OLD}/.OpenPanelActivity")
    at("QuickAddActivity")
    back()


@step("The home screen icon opens the full app, with the old entry kept")
def _():
    tap_icon()
    at("MotherActivity")
    tap("History")
    assert find("73.00"), "the old expense is missing"


@step("The button opens the panel over the full app, and Back returns")
def _():
    press_button()
    at("QuickAddActivity")
    assert find("Next") or find("Enter an amount"), "the panel is empty"
    shot("panel-over-app")
    back()
    at("MotherActivity")


@step("The button opens the panel from the home screen and saves")
def _():
    home()
    press_button()
    at("QuickAddActivity")
    spend("41")
    time.sleep(2)
    assert APP not in top(), top() + " stayed open"


@step("No tap on the number keys is lost, however fast")
def _():
    lost = []
    for pause in (.25, .1, 0, 0):
        home()
        press_button()
        at("QuickAddActivity")
        assert find("Enter an amount"), "not empty"
        time.sleep(1)
        keys = {t: b for t, _, b in nodes() if re.fullmatch(r"\d", t)}
        # The places are read once, before the first digit, as a thumb would.
        sh(f"; sleep {pause}; ".join(f"input tap {(keys[d][0] + keys[d][2]) // 2} {(keys[d][1] + keys[d][3]) // 2}" for d in "7382619"))
        time.sleep(1)
        after = nodes()
        shown = [t for t, _, _ in after if t.startswith("৳")]
        if not any(re.sub(r"\D", "", t) == "7382619" for t in shown):
            lost.append(f"{shown} with {pause} s between")
        moved = max(abs(b[1] - keys[t][1]) for t, _, b in after if t in keys)
        if moved > 2:
            lost.append(f"the keys moved by {moved} pixels")
        for _ in range(7):
            tap("Delete last digit")
        back()
    assert not lost, "; ".join(lost)


@step("The keys are still where they were three seconds after opening")
def _():
    moved = []
    for _ in range(3):
        home()
        press_button()
        at("QuickAddActivity")
        places = []
        for _ in range(3):
            places.append({t: b[1] for t, _, b in nodes() if re.fullmatch(r"\d", t)})
            time.sleep(1)
        moved.append(max(abs(p[k] - places[0][k]) for p in places for k in places[0]))
        back()
    assert max(moved) <= 2, f"moved by {moved} pixels"


@step("The button works after the app was fully closed")
def _():
    times = []
    for _ in range(5):
        sh(f"am force-stop {APP}")
        adb("logcat", "-c")
        time.sleep(1)
        press_button()
        at("QuickAddActivity")
        time.sleep(1.5)
        times += re.findall(r"Panel ready in (\d+) ms", adb("logcat", "-d", "-s", "QuickAdd:I"))
        back()
    return "ready in " + ", ".join(times) + " ms on this virtual phone"


@step("The button works without the old Quick Add app")
def _():
    r = adb("uninstall", OLD)
    assert "Success" in r, r
    home()
    press_button()
    at("QuickAddActivity")
    back()


@step("Both entries are in History")
def _():
    tap_icon()
    at("MotherActivity")
    tap("History")
    assert find("41.00") and find("73.00"), "an entry is missing"
    home()
    tap_icon()
    at("MotherActivity")
    time.sleep(1.5)
    assert "mInputShown=true" not in sh("dumpsys input_method"), "the keyboard opened by itself"


@step("Holding the icon offers Quick Add")
def _():
    assert "id=quick_add" in sh("dumpsys shortcut"), "not registered"


@step("The Quick Settings tile opens the panel", needed=False)
def _():
    home()
    sh(f"cmd statusbar add-tile {APP}/.QuickAddTile")
    time.sleep(3)
    tries = []
    for scale in (0, 1):
        # Phones in people's hands have their animations on.
        for k in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            sh(f"settings put global {k} {scale}")
        home()
        sh("cmd statusbar expand-settings")
        time.sleep(2.5)
        # Some phones open on the last page of tiles.
        w, h = size()
        for _ in range(8):
            if find("Quick Add", wait=1):
                break
            sh(f"input swipe {int(w * .15)} {int(h * .28)} {int(w * .9)} {int(h * .28)} 150")
            time.sleep(1.5)
        tap("Quick Add")
        try:
            at("QuickAddActivity", wait=8)
            tries.append((scale, "opened"))
        except AssertionError as e:
            shot(f"tile-animations-{scale}")
            tries.append((scale, str(e)))
        sh("cmd statusbar collapse")
        time.sleep(1)
        if "QuickAddActivity" in top():
            back()
    for k in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        sh(f"settings put global {k} 0")
    assert tries[1][1] == "opened", str(tries)
    return "" if tries[0][1] == "opened" else "only with animations on: " + tries[0][1]


@step("Other apps can't open the full app directly")
def _():
    r = sh(f"am start -n {APP}/.MotherActivity")
    assert "Denial" in r or "not exported" in r, r


@step("The panel fits sideways")
def _():
    home()
    sh("settings put system accelerometer_rotation 0; settings put system user_rotation 1")
    time.sleep(2)
    try:
        press_button()
        at("QuickAddActivity")
        tap("5", exact=True)
        assert find("Next"), "Next is out of reach"
        shot("sideways")
    finally:
        back()
        sh("settings put system user_rotation 0")
        time.sleep(2)


@step("Every tab opens")
def _():
    tap_icon()
    at("MotherActivity")
    for t in ("Home", "History", "Accounts", "Planned", "Settings"):
        tap(t, exact=True)
        time.sleep(.8)
        shot("tab-" + t.lower())


@step("Back leaves the app, and the icon returns to the same tab")
def _():
    tap("Accounts", exact=True)
    assert find("Import statement"), "not on Accounts"
    back()
    time.sleep(1)
    assert APP not in top(), "Back didn't leave"
    tap_icon()
    at("MotherActivity")
    assert find("Import statement"), "the tab was forgotten"


@step("A new person gets through the guide")
def _():
    adb("uninstall", APP)
    r = adb("install", "phone-tests/fin-track-new.apk", t=180)
    assert "Success" in r, r
    tap_icon()
    at("MotherActivity")
    assert find("Log a payment", wait=40), "no guide"
    shot("guide-1")
    tap("Set it up")
    time.sleep(1)
    shot("guide-2")
    tap("Done, let me try it")
    time.sleep(1)
    shot("guide-3")
    press_button()
    at("QuickAddActivity")
    back()
    at("MotherActivity")
    assert find("It works!"), "the guide didn't notice the button"
    tap("Start using")
    time.sleep(1.5)
    press_button()
    at("QuickAddActivity")
    spend("12")


@step("No crash or freeze")
def _():
    freezes = [l for l in adb("logcat", "-d").splitlines() if "ANR in " + APP in l]
    crash = adb("logcat", "-b", "crash", "-d") + "\n".join(freezes)
    assert APP not in crash, crash[-3000:]
    return f"the virtual phone's own apps froze {len(popups)} times" if popups else ""


info = {k: sh("getprop " + p).strip() for k, p in dict(android="ro.build.version.release", api="ro.build.version.sdk").items()}
info["size"] = "%dx%d" % size()
open("out/logcat.txt", "w").write(adb("logcat", "-d"))
json.dump(dict(phone=os.environ.get("PHONE"), **info, results=results), open("out/results.json", "w"), indent=1)
with open(os.environ.get("GITHUB_STEP_SUMMARY", "out/summary.md"), "a") as f:
    f.write(f"### {os.environ.get('PHONE')} ({info['size']})\n\n| | Check | Note |\n|---|---|---|\n")
    for r in results:
        mark = "✅" if r["ok"] else "❌" if r["needed"] else "⚠️"
        f.write(f"| {mark} | {r['name']} | {str(r['note'])[:200].replace(chr(10), ' ').replace('|', '/')} |\n")
sys.exit(any(r["needed"] and not r["ok"] for r in results))
