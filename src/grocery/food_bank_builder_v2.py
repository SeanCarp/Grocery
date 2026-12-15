import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
import pathlib
from urllib.parse import quote
import os, sys, shutil, random, json, time
from datetime import datetime

from bs4 import BeautifulSoup
from seleniumbase import sb_cdp

from grocery.browser import * 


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
    method: CollectionType
    endpoint: str | None = None

    product_list_div: str | None = None
    show_more_button: str | None = None
    product_item_li: str | None = None
    tile_text_a: str | None = None
    price_span: str | None = None
    size_span: str | None = None
    unit_price_span: str | None = None

    @property
    def supported(self) -> bool:
        return self.endpoint is not None

GroceryStores = {
    StoreDefinition.FOODLION: GroceryStore(
         CollectionType.SCRAPE, "https://foodlion.com/product-search/{}?searchRef=&semanticSearch=false",
        'ul.content-behind.product-list.product-list-quint',
        'button#show-more-button[type="submit"].button.button--prime.button--second.button-width--lg',
        'li.tile.product-cell.product-grid-cell',
        'a.product-grid-cell_name-text',
        'span.product-grid-cell_main-price',
        'span.product-grid-cell_size',
        'span.product-grid-cell_unit',
    ),
    StoreDefinition.GIANT: GroceryStore(
         CollectionType.SCRAPE, "https://giantfood.com/product-search/{}?searchRef=&semanticSearch=false",
        'ul.content-behind.product-list.product-list-quint',
        'button#show-more-button[type="submit"].button.button--prime.button--second.button-width--lg',
        'li.tile.product-cell.product-grid-cell',
        'a.product-grid-cell_name-text',
        'span.product-grid-cell_main-price',
        'span.product-grid-cell_size',
        'span.product-grid-cell_unit',
    ),
    StoreDefinition.SAMSCLUB: GroceryStore(
        CollectionType.SCRAPE, "https://www.samsclub.com/search?q={}",
    ),
    StoreDefinition.WALMART: GroceryStore(
        CollectionType.SCRAPE, "https://www.walmart.com/search?q={}",
    ),
    StoreDefinition.GIANTEAGLE: GroceryStore(
        CollectionType.SCRAPE, "https://www.gianteagle.com/grocery/search?q={}",
    ),
    StoreDefinition.WEGMANS: GroceryStore(
        CollectionType.API,
    ),
    StoreDefinition.TARGET: GroceryStore(
        CollectionType.API,
    ),
    StoreDefinition.KROGER: GroceryStore(
        CollectionType.API,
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
    parser.add_argument("--output_dir", help="Location for the generated data")

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--headed", action="store_const", dest="browser_mode")
    mode.add_argument("--headless", action="store_const", dest="browser_mode")
    parser.set_defaults(output_dir=str(pathlib.Path().resolve()))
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

def browser_search(store: GroceryStore, search_term: str, headless: bool, browser: str="chrome",
                        use_my_profile: bool=False) -> BeautifulSoup:
    """Load every search result (Show More until it disappears); return the list of links"""
    # BUG: Only going to work with .com right now, out-of-scope
    homepage_url = store.endpoint.split(".com")[0] + ".com"
    search_url = store.endpoint.format(quote(search_term, safe=""))
    profile_dir, launch_options = browser_launch(browser, use_my_profile)

    try:
        # TODO: Seriously, what is the point of setting headed and headless
        # BUG: I currently, always have to solve the CAPTCHA why is .solve_captcha() not working
        # BUG: Why is profile loading never working? It might be
        # BUG: "X11 display failed! Will use regular xvfb!" I use Wayland
        sb = sb_cdp.Chrome(
            homepage_url, headed=not headless, headles=headless, user_data_dir=str(profile_dir), **launch_options
        )
    except BaseException:
        if use_my_profile:
            shutil.rmtree(profile_dir, ignore_errors=True)
        raise Exception("Something went wrong with the browser")

    try:
        # Access Search Results
        wait_for_access(sb, headless)        
        sb.open(search_url)
        return BeautifulSoup(sb.get_html(), "html.parser").select_one(store.product_list_div)
    
    except Exception as e:
        raise Exception(e)
    finally:
        sb.quit()
        if use_my_profile:
            remove_profile(profile_dir) 

def web_results_parse(store: GroceryStore, div_list: BeautifulSoup) -> list:
    # TODO: Add a coupon_available field
    # TODO: If something goes wrong there needs to be a better way without losing the rest of the data
    tiles = div_list.select(store.product_item_li)

    # Works for food lion
    product_list = []
    for tile in tiles:
        product = tile.select_one(store.tile_text_a)
        if not product:
            print("Product not a perfect match")
            continue
        product_list.append({
            "title": str(product.get_text()),
            "product_link": str(product.get('href')),
            "price": str(tile.select_one(store.price_span).text),
            "size": str(tile.select_one(store.size_span).text),
            "unit_price": str(tile.select_one(store.unit_price_span).text)
        })
    return product_list





def run_search(store_name: StoreDefinition, search_term: str, headless: bool = False, 
               store_id: str = "chrome", browser: str | None = None, use_my_profile: bool = False,
               output_dir: str = None):
    """Seach one store, save every result, cleaned up and parsed."""
    # TODO: Use a real location for better food pricing
    store = GroceryStores[store_name]
    if not store.supported:
        raise NotImplementedError(f"{store_name.value} search is not built yet.")

    product_list = []
    product_list_path = f"{output_dir}/data/{store_name.value}/{search_term}"
    os.makedirs(product_list_path, exist_ok=True)
    product_list_path += "/list.jsonl"

    metadata = {
        "grocery_store": store_name.value,
        "search_term": search_term,
        "date_created": datetime.now().strftime("%Y-%m-%d"),
        "date_updated": datetime.now().strftime("%Y-%m-%d"),
        "source_url": store.endpoint,
        }          

    try:
        # TODO: API Implementation not implemented yet
        if store.method == CollectionType.API:
            print(f"Searching {store_name.value} for {search_term} through its public API...")
            # product_list = store.api_search()
        else:
            print(f"Searching {store_name.value} for {search_term} in {browser}...")
            raw_html = browser_search(store, search_term, headless, browser, use_my_profile)
            product_list = web_results_parse(store, raw_html)

        # Write the JSON (list.json)
        with open(product_list_path, encoding="utf-8") as f:
            existing = json.load(f)
        if isinstance(existing, dict):
            existing["metadata"]["date_updated"] = metadata["date_created"]
            existing["metadata"]["item_count"] = len(product_list)
            existing["metadata"]["products"].extend(product_list)

    except (FileNotFoundError, json.JSONDecodeError):
        existing = {"metadata": metadata, "products": product_list}

    except Exception as e:
        print(f"Search Failed: {e}")
        return

    with open(product_list_path, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False)
        print("json wrote to", product_list_path)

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
        run_search(store_name, search_term, headless, args.store_id, args.browser, args.use_my_profile, args.output_dir)

    except (RuntimeError, OSError) as error:
        print(f"Search failed: {error}")
    except KeyboardInterrupt:
        print("\nSearch canceled.", file=sys.stderr)

if __name__ == "__main__":
    main()