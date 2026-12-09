import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from urllib.parse import quote
import os, sys, shutil, random, json, time

from seleniumbase import sb_cdp
from seleniumbase.core import detect_b_ver


# Custom Enums
class CollectionType(Enum):
    SCRAPE = "scrape"
    API = "api"

class StoreDefinition(str, Enum):
    FOODLION = "Food Lion"
    GIANT = "Giant Foods"
    SAMSCLUB = "Sams Club"
    WALMART = "Walmart"
    WEGMANS = "Wegmans"
    TARGET = "Target"
    KROGER = "Kroger"
    GIANTEAGLE = "Giant Eagle"

@dataclass(frozen=True)
class GroceryStore:
    endpoint: str
    method: CollectionType
    search_path: str | None = None
    api_search: str | None = None

    @property
    def supported(self) -> bool:
        return self.search_path is not None or self.api_search is not None

GroceryStores = {
    StoreDefinition.FOODLION: GroceryStore(
        "https://foodlion.com", CollectionType.SCRAPE,
        "/product-search/{}?searchRef=&semanticSearch=false"
    ),
    StoreDefinition.GIANT: GroceryStore(
        "https://giantfood.com", CollectionType.SCRAPE,
        "/product-search/{}?searchRef=&semanticSearch=false"
    ),
    StoreDefinition.SAMSCLUB: GroceryStore(
        "https://www.samsclub.com", CollectionType.SCRAPE,
        "/search?q={}",
    ),
    StoreDefinition.WALMART: GroceryStore(
        "https://www.walmart.com", CollectionType.SCRAPE,
        "/search?q={}",
    ),
    StoreDefinition.GIANTEAGLE: GroceryStore(
        "https://www.gianteagle.com", CollectionType.SCRAPE,
        "grocery/search?q={}",
    ),
    StoreDefinition.WEGMANS: GroceryStore(
        "https://www.wegmans.com", CollectionType.API,
    ),
    StoreDefinition.TARGET: GroceryStore(
        "https://www.target.com", CollectionType.API,
    ),
    StoreDefinition.KROGER: GroceryStore(
        "https://www.kroger.com", CollectionType.API
    ),
}
SUPPORTED_STORES = [name for name, store in GroceryStores.items() if store.supported]
BROWSERS = ["chrome", "brave"]

def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """ Grabs the arguments from the command line.
        
    Args:
        argv (Sequence[str] | None, optional): Arguments to parse. Defaults to sys.argv.

    Returns:
        argparse.Namespace: store, search, output_dir, store_id and browser_mode
    """
    parser = argparse.ArgumentParser(description="Saving all the public grocery search results.")

    store_names = ", ".join(f'"{name.value}"' for name in SUPPORTED_STORES)
    parser.add_argument("--store", help=f"retailer: {store_names}")
    parser.add_argument("--search", help="Search Term")
    parser.add_argument("--output-dir", default="wepages", help="parent output directory")
    parser.add_argument("--store-id", help=f"Store number")
    parser.add_argument("--browser", choices=BROWSERS, default="chrome")
    parser.add_argument("--use-my-profile", action="store_true")

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--headed", action="store_const", dest="browser_mode")
    mode.add_argument("--headless", action="store_const", dest="browser_mode")
    parser.set_defaults(browser_mode="auto")
    return parser.parse_args(argv)

def prompt_grocery_store() -> StoreDefinition:
    """Grabs the grocery store the user wants, forces it be within the supported list
    
    Returns:
        StoreDefinition: The store's name, used as the key into GroceryStores
    """
    menu = ", ".join(f"{index + 1}: {name.value}" for index, name in enumerate(SUPPORTED_STORES))
    while True:
        choice_text = input(f"Select a store ({menu}): ").strip()
        if choice_text.isdigit() and 1 <= int(choice_text) <= len(SUPPORTED_STORES):
            return SUPPORTED_STORES[int(choice_text) - 1]
        print(f"Please select a number between 1 and {len(SUPPORTED_STORES)}.")

#################### BROWSER #########################################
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


def wait_for_access(sb, headless: bool):
    """Return once no DataDome challenge is showing; raise if it cannot be passed"""
    # TODO: Somebody verify that a human does not need to slide, and maybe headed is needed
    deadline = time.monotonic() + 120
    prompted = False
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

def browser_search(store: GroceryStore, search_term: str, headless: bool, browser: str="chrome",
                        use_my_profile: bool=False):
    """Load every search result (Show More until it disappears); return the list of links"""
    if store.search_path is None:
        raise NotImplementedError(f"No search URL for {store.endpoint} yet.")
    search_url = store.endpoint + store.search_path.format(quote(search_term, safe=""))
    profile_dir, launch_options = browser_launch(browser, use_my_profile)

    try:
        # TODO: Seriously, what is the point of setting headed and headless
        sb = sb_cdp.Chrome(
            store.endpoint, headed=not headless, headles=headless, user_data_dir=str(profile_dir), **launch_options
        )
    except BaseException:
        if use_my_profile:
            shutil.rmtree(profile_dir, ignore_errors=True)
        raise Exception("Something went wrong with the browser")

    hard_blocked = False
    try:
        sb.sleep(random.uniform(4.0, 6.0))
        sb.open(store.endpoint)
        sb.sleep(random.uniform(2.0, 3.0))
        wait_for_access(sb, headless)
        sb.open(search_url)
        sb.sleep(random.uniform(2.0, 3.0))
        if not wait_for_results(sb, headless):
            print(f"No products matched {search_term}")
            return []
    


#################### BROWSER #########################################
    

def run_search(store_name: StoreDefinition, search_term: str, headless: bool = False, 
               store_id: str = "chrome", browser: str | None = None, use_my_profile: bool = False):
    """Seach one store, save every result, cleaned up and parsed."""
    # TODO: Use a real location for better food pricing
    store = GroceryStores[store_name]
    if not store.supported:
        raise NotImplementedError(f"{store_name.value} search is not built yet.")

    try:
        # TODO: API Implementation not implemented yet
        if store.method == CollectionType.API:
            print(f"Searching {store_name.value} for {search_term} through its public API...")
            # product_list = store.api_search()
        else:
            print(f"Searching {store_name.value} for {search_term} in {browser}...")
            product_list = browser_search(store, search_term, headless, browser, use_my_profile)
    except Exception as e:
        print(f"Search Failed: {e}")

    return product_list


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        # Headless / Headed Display
        if args.browser_mode == "auto":
            # macOS and Winodws always habe a display
            if sys.platform.startswith("linux"):
                headless = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
            else:
                headless = True
        else:
            headless = args.browser_mode == "headless"

        # Run search
        store_name = args.store or prompt_grocery_store()
        search_term = (args.search or "").strip() or input("Enter a search term [Bread]: ").strip() or "Bread"
        run_search(store_name, search_term, args.output_dir, headless, args.store_id, args.browser, args.use_my_profile)

    except (RuntimeError, OSError) as error:
        print(f"Search failed: {error}")
    except KeyboardInterrupt:
        print("\nSearch canceled.", file=sys.stderr)

if __name__ == "__main__":
    main()