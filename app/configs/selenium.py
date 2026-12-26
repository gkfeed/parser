from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.remote.client_config import AuthType, ClientConfig
from selenium.webdriver.remote.webdriver import WebDriver

from app.configs.env import BLOOD_BROWSER_TOKEN, BLOOD_BROWSER_URL, SELENIUM_DOCKER_URL
from app.utils.is_in_docker import IS_IN_DOCKER
from app.utils.selenium import GridWebDriver

SELENIUM_COOKIES_PATH = "/data/cookies.pkl"
IS_HEADLESS = True
FALLBACK_TO_EXTERNAL_SELENIUM = False
_CHROME_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/149.0.0.0 Safari/537.36"
)
_REMOTE_COMMAND_TIMEOUT_SECONDS = 60


def get_driver() -> WebDriver:
    if BLOOD_BROWSER_URL:
        return webdriver.Remote(
            BLOOD_BROWSER_URL,
            options=webdriver.ChromeOptions(),
            client_config=_remote_config(BLOOD_BROWSER_URL, BLOOD_BROWSER_TOKEN),
        )

    if IS_IN_DOCKER:
        return _get_docker_driver()

    if not Path("/usr/bin/chromedriver").exists():
        raise ValueError("chromedriver (chromium) should be installed")

    if IS_HEADLESS:
        return _get_local_headless_chrome_driver()
    return _get_local_chrome_driver()


def _get_local_chrome_driver() -> WebDriver:
    return webdriver.Chrome(
        service=Service(executable_path="/usr/bin/chromedriver"),
        options=webdriver.ChromeOptions(),
    )


def _get_docker_driver() -> WebDriver:
    return GridWebDriver(
        SELENIUM_DOCKER_URL,
        options=_get_chrome_options(),
        client_config=_remote_config(SELENIUM_DOCKER_URL),
    )


def _remote_config(url: str, token: str = "") -> ClientConfig:
    return ClientConfig(
        remote_server_addr=url,
        auth_type=AuthType.BEARER if token else AuthType.BASIC,
        token=token,
        timeout=_REMOTE_COMMAND_TIMEOUT_SECONDS,
        # urllib3 retries DELETE by default, multiplying a quit timeout.
        init_args_for_pool_manager={"init_args_for_pool_manager": {"retries": 0}},
    )


def _get_local_headless_chrome_driver() -> WebDriver:
    options = _get_chrome_options()
    options.add_argument("--headless")
    return webdriver.Chrome(
        service=Service(executable_path="/usr/bin/chromedriver"),
        options=options,
    )


def _get_chrome_options() -> webdriver.ChromeOptions:
    options = webdriver.ChromeOptions()
    # Chrome identifies itself as HeadlessChrome by default. Some sites, including
    # Rezka's Anubis protection, reject that user agent before serving a challenge.
    options.add_argument(f"--user-agent={_CHROME_USER_AGENT}")
    # VK rejects its robot challenge when Chromium exposes WebDriver automation.
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    return options
