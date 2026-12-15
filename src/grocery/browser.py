# TODO: This really should be a library but it is fine like this for now
# Python library for handling Selenium browser functions
import os, sys, shutil, random, json, time

from mycdp import input_ as cdp_input
from seleniumbase import sb_cdp
from seleniumbase.core import detect_b_ver

from pathlib import Path
# Where each browser keeps your everyday profile. --use-my-profile copies it, never opens it directly.
PERSONAL_PROFILES = {
    "chrome": {
        "linux": "~/.config/google-chrome",
        "darwin": "~/Library/Application Support/Google/Chrome",
        "win32": "%LOCALAPPDATA%/Google/Chrome/User Data",
    },
    "brave": {
        "linux": "~/.config/BraveSoftware/Brave-Browser",
        "darwin": "~/Library/Application Support/BraveSoftware/Brave-Browser",
        "win32": "%LOCALAPPDATA%/BraveSoftware/Brave-Browser/User Data",
    },
}

DATADOME_CHALLENGE_HTML = """(() => {
  const frame = document.querySelector('iframe[src*="captcha-delivery.com"]');
  return frame ? new URL(frame.src).searchParams.get('t') || 'unknown' : null;
})()"""

# TODO: Is this necessary or is this too pedatanic
PROFILE_COPY_SKIP = shutil.ignore_patterns(
    "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache", "CacheStorage",
    "ScriptCache", "Singleton*", "LOCK", "lockfile",
)

def browser_binary(browser: str) -> str:
    binary = detect_b_ver.get_binary_location(browser)
    if not binary or not os.path.exists(binary):
        raise RuntimeError(f"Could not find {browser.title()}. Install it or chose another --browser.")
    return binary

def personal_profile(browser: str) -> Path:
    platform = "linux" if sys.platform.startswith("linux") else sys.platform
    return Path(os.path.expandvars(os.path.expanduser(PERSONAL_PROFILES[browser][platform])))

def copy_personal_profile(browser: str) -> tuple[Path, str]:
    """Copy your last-used profile and 'Local State' (it holds the cookie key on Windows).

    Returns the copy's user data folder and the profile folder name inside it.
    """
    # TODO: Is there a risk using your personal profile? Being banned?
    # TODO: Does that mean the only way to run this on Windows is using your own profile? OUT-OF-SCOPE
    source = personal_profile(browser)
    if not (source / "Local State").is_file():
        raise RuntimeError(f"No {browser.title()} profile found in {source}.")
    local_state = json.loads((source / "Local State").read_text(encoding="utf-8"))
    profile = local_state.get("profile", {}).get("last_used") or "Default"

    # TODO: I think I can write this line better
    destination = Path.home() / ".cache" / "grocery" / f"{browser}-profile"
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source / profile, destination / profile, ignore=PROFILE_COPY_SKIP)
    shutil.copy2(source / "Local State", destination / "Local State")
    return destination, profile

def linux_password_store() -> str:
    """The keyring holding the cookie key. SeleniumBase passes --password-store=basic, which
    cannot read cookies saved by your everyday browser."""
    if "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        version = os.environ.get("KDE_SESSION_VERSION", "")
        return f"kwallet{version}" if version in ("5", "6") else "kwallet"
    return "gnome-libsecret"

def browser_launch(browser: str, use_my_profile: bool):
    """Return the user data folder to use and the extra sb_cdp.Chrome options"""
    options = {"browser_executable_path": browser_binary(browser)}
    if not use_my_profile:
        # TODO: Think about making this an arguement
        project_dir = Path(__file__).resolve().parent
        return project_dir / f".{browser}-profile", options

    # TODO: So I am assuming the linux thing is good, but is this not required for Win or MAC??
    profile_dir, profile = copy_personal_profile(browser)
    options["browser_args"] = [f"--profile-directory={profile}"]
    if sys.platform.startswith("linux"):
        options["browser_args"].append(f"--password-store={linux_password_store()}")
    return profile_dir, options

def datadome_challenge(sb):
    """Return the DataDome challenge type ('bv' or 'fe'), or None when the page is clear."""
    try:
        challenge = sb.evaluate(DATADOME_CHALLENGE_HTML)
    except Exception:
        return None
    return None if challenge == "unknown" else challenge


def remove_profile(profile_dir: Path):
    """Delete a profile folder. The browse still writes its settings for a moment after quit()."""
    if not profile_dir.exists():
        return
    for _ in range(10):
        shutil.rmtree(profile_dir, ignore_errors=True)
        if not profile_dir.exists():
            return
        time.sleep(1)


def wait_for_access(sb, headless: bool):
    """Return once no DataDome challenge is showing; raise if it cannot be passed"""
    # TODO: Somebody verify that a human does not need to slide, and maybe headed is needed
    deadline = time.monotonic() + 120
    prompted = False
    sb.sleep(random.uniform(3.0, 5.0))
    while challenge := datadome_challenge(sb):
        if challenge == "bv":
            raise Exception("DataDome blocked this browser/IP ('Access is temporarily restricted'). ")
        if headless:
            raise Exception("DataDome wants a CAPTCHA. Rerun with --headed and complete it once.")
        if time.monotonic() > deadline:
            raise Exception("DataDome CAPTCHA was not completed within 120 seconds.")
        if not prompted:
            print("DataDome CAPTCHA: complete the slider in the browser window (remembered by the profile).")
            prompted = True
        sb.sleep(1)

def send_mouse(sb, kind: str, x: float, y: float, **details) -> None:
    sb.loop.run_until_complete(sb.page.send(cdp_input.dispatch_mouse_event(kind, x=x, y=y, **details)))

def human_click(sb, selector: str, pointer: list[float]) -> None:
    """Wheel-scroll to the element, glide the pointer onto it, then press and release.

    sb.click() jumps the page, clicks the exact centre with no mouse movement, and flashes an
    overlay into the page. DataDome hard-blocked that on the first Show More click.
    pointer is the current [x, y] mouse position and is updated in place.
    """
    rect = f"""(() => {{
      const r = document.querySelector({json.dumps(selector)}).getBoundingClientRect();
      return [r.left, r.top, r.width, r.height, innerHeight, scrollY];
    }})()"""
    last_scroll = None
    for _ in range(60):
        left, top, width, height, view_height, scroll = sb.evaluate(rect)
        if 60 < top and top + height < view_height - 60 or scroll == last_scroll:
            break  # comfortably on screen, or the page cannot scroll any further
        last_scroll = scroll
        distance = top + height / 2 - view_height / 2
        step = random.uniform(200, 420)
        send_mouse(sb, "mouseWheel", *pointer, delta_x=0, delta_y=max(-step, min(step, distance)))
        sb.sleep(random.uniform(0.25, 0.6))
    sb.sleep(random.uniform(0.3, 0.9))
    left, top, width, height, _, _ = sb.evaluate(rect)

    # Eased, slightly curved path (quadratic Bezier) to a random point on the element.
    start = tuple(pointer)
    target = (left + width * random.uniform(0.25, 0.75), top + height * random.uniform(0.3, 0.7))
    bend = (
        (start[0] + target[0]) / 2 + random.uniform(-120, 120),
        (start[1] + target[1]) / 2 + random.uniform(-80, 80),
    )
    steps = random.randint(18, 34)
    for step_number in range(1, steps + 1):
        t = step_number / steps
        t = t * t * (3 - 2 * t)
        x = (1 - t) ** 2 * start[0] + 2 * (1 - t) * t * bend[0] + t ** 2 * target[0]
        y = (1 - t) ** 2 * start[1] + 2 * (1 - t) * t * bend[1] + t ** 2 * target[1]
        send_mouse(sb, "mouseMoved", x, y)
        sb.sleep(random.uniform(0.008, 0.03))
    pointer[:] = target

    sb.sleep(random.uniform(0.1, 0.35))
    press = {"button": cdp_input.MouseButton.LEFT, "click_count": 1}
    send_mouse(sb, "mousePressed", *target, buttons=1, **press)
    sb.sleep(random.uniform(0.06, 0.16))
    send_mouse(sb, "mouseReleased", *target, buttons=0, **press)