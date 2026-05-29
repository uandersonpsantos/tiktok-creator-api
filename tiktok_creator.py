#!/usr/bin/env python3
"""
TikTok Account Creator Bot
===========================
One run: prompt for email and verification code, then create one TikTok account.

Flow:
  0. Init session (GET tiktok.com → cookies + device_id)
  3. store_region × 3 domains
  4. verify_age
  5. get_passport_domain (region)
  6. send_code (verification email)
  7. User enters 6-digit code via stdin
  8. register_verify_login
  9. auth_broadcast × 3
  10. relogin (user/login)
  11. auth_broadcast × 3
  → Saves username:password:email:sessionid to accounts.txt
"""

import os
import sys
import json
import time
import random
import string
import hashlib
import base64
import re
import signal
import logging
import subprocess
from datetime import date, timedelta
from urllib.parse import urlencode

from dotenv import load_dotenv
load_dotenv()

import requests
from curl_cffi.requests import Session
from faker import Faker

# ─── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)
log = logging.getLogger(__name__)

# ─── Global settings ────────────────────────────────────────────────────
PROXY = os.getenv("PROXY", "http://55wa3okgwv.cn.fxdx.in:17034")
PROXIES = {"http": PROXY, "https": PROXY}

SIG_SERVER_URL = "http://localhost:8080"
SIG_SERVER_PORT = 8080
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
SIG_SERVER_DIR = os.path.join(PROJECT_ROOT, "tiktok-signature")

ACCOUNTS_FILE = "accounts.txt"
FAILED_ACCOUNTS_FILE = "failed_accounts.txt"


# TikTok
# Note: UA must match the signature server (Safari/Mac)
UA_SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.6 Safari/605.1.15"
)
IMPERSONATE = "safari18_0"  # curl_cffi TLS fingerprint (Safari 18)

BROADCAST_DOMAINS = [
    "us.tiktok.com",
    "login-no1a.www.tiktok.com",
    "web-sg.tiktok.com",
]


fake = Faker("pt_BR")
sig_server_proc = None  # Node.js signature server process


# ═══════════════════════════════════════════════════════════════════════════════
# SIGNATURE SERVER
# ═══════════════════════════════════════════════════════════════════════════════

def setup_signature_server() -> bool:
    """
    Stop any running signature server instance and start a fresh one.
    """
    global sig_server_proc

    # Kill any node process on the port before starting
    log.info("Stopping previous signature server instances...")
    if sys.platform == "win32":
        try:
            # Find and kill processes using the port
            subprocess.run(
                f"for /f \"tokens=5\" %a in ('netstat -ano ^| findstr :{SIG_SERVER_PORT}') do taskkill /F /PID %a",
                shell=True, capture_output=True,
            )
        except Exception:
            pass
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "node.exe"],
                capture_output=True,
            )
        except Exception:
            pass
    else:
        try:
            subprocess.run(
                f"fuser -k {SIG_SERVER_PORT}/tcp", shell=True, capture_output=True
            )
        except Exception:
            pass
    time.sleep(2)  # wait for port to be released

    if not os.path.isdir(SIG_SERVER_DIR):
        log.error(f"Signature server directory not found: {SIG_SERVER_DIR}")
        return False
    log.info(f"Starting signature server at {SIG_SERVER_DIR}...")
    creation_flags = (
        subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    )
    sig_server_proc = subprocess.Popen(
        ["node", "server.mjs"],
        cwd=SIG_SERVER_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={
            **os.environ,
            "PORT": str(SIG_SERVER_PORT),
            "PROXY_ENABLED": os.getenv("PROXY_ENABLED", "false"),
            "PROXY_HOST": os.getenv("PROXY_HOST", ""),
            "PROXY_USER": os.getenv("PROXY_USER", ""),
            "PROXY_PASS": os.getenv("PROXY_PASS", ""),
        },
        creationflags=creation_flags,
    )

    # Wait up to 90 seconds (server loads browser and navigates to TikTok)
    log.info("Waiting for signature server to start (may take ~60s)...")
    for attempt in range(90):
        time.sleep(1)
        # Check if process died
        if sig_server_proc.poll() is not None:
            err = sig_server_proc.stderr.read().decode("utf-8", "replace")
            log.error(f"Signature server exited early: {err[:400]}")
            return False
        # Test health endpoint
        try:
            r = requests.get(f"{SIG_SERVER_URL}/health", timeout=2)
            if r.status_code == 200:
                log.info(f"Signature server ready (after {attempt + 1}s).")
                return True
        except Exception:
            pass

    log.error("Signature server not ready within 90s.")
    return False


def stop_signature_server():
    """Stop the signature server process (if started by us)."""
    global sig_server_proc
    if sig_server_proc and sig_server_proc.poll() is None:
        log.info("Stopping signature server...")
        if sys.platform == "win32":
            sig_server_proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            sig_server_proc.terminate()
        try:
            sig_server_proc.wait(timeout=5)
        except Exception:
            sig_server_proc.kill()


def sign_url(url: str) -> dict | None:
    """
    Send a URL to the signature server and return the response 'data' dict.
    Useful keys: signed_url, x-bogus, x-gnarly, cookies, navigator.user_agent
    Returns None on failure.
    """
    try:
        resp = requests.post(
            f"{SIG_SERVER_URL}/signature",
            json={"url": url},
            timeout=20,
        )
        if resp.status_code != 200:
            log.error(f"sign_url HTTP {resp.status_code}: {resp.text[:200]}")
            return None
        payload = resp.json()
        if payload.get("status") != "ok":
            log.error(f"sign_url status not ok: {payload}")
            return None
        return payload.get("data", {})
    except Exception as e:
        log.error(f"sign_url exception: {e}")
        return None


def get_signed_url(url: str) -> str:
    """
    Return signed URL (with X-Bogus and X-Gnarly) or the original URL on failure.
    """
    result = sign_url(url)
    if result and result.get("signed_url"):
        return result["signed_url"]
    log.warning(f"Failed to sign URL, using original: {url[:80]}...")
    return url


def get_sig_user_agent() -> str:
    """Return the signature server user_agent (Safari/Mac)."""
    try:
        result = sign_url("https://www.tiktok.com/api/item/list/?aid=1988&count=1")
        if result and result.get("navigator"):
            return result["navigator"].get("user_agent", UA_SAFARI)
    except Exception:
        pass
    return UA_SAFARI


def seed_session_from_sig_server(session: Session) -> str | None:
    """
    Seed the curl_cffi session with cookies from the signature server browser.
    Keeps ttwid (cookie) and msToken (URL param) consistent — both from the same
    browser, avoiding error_code 4.
    Returns tt_csrf_token from the server or None on failure.
    """
    try:
        result = sign_url("https://www.tiktok.com/api/item/list/?aid=1988&count=1")
        if not result:
            return None
        cookies_str = result.get("cookies", "")
        if not cookies_str:
            log.warning("  seed_session: no cookies returned by sig server.")
            return None

        SEED_COOKIES = {"ttwid", "tt_csrf_token", "tt_chain_token", "msToken", "_waftokenid"}
        seeded = []
        tt_csrf = None
        for part in cookies_str.split(";"):
            part = part.strip()
            if "=" not in part:
                continue
            name, _, value = part.partition("=")
            name = name.strip()
            value = value.strip()
            if name in SEED_COOKIES and value:
                session.cookies.update({name: value})
                seeded.append(name)
                if name == "tt_csrf_token":
                    tt_csrf = value

        log.info(f"  Session seeded with sig server cookies: {seeded}")
        return tt_csrf
    except Exception as e:
        log.warning(f"  Failed to seed session from sig server: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# ENCODING MIX_MODE=1
# ═══════════════════════════════════════════════════════════════════════════════

def encode_field(value: str) -> str:
    """
    TikTok mix_mode=1: XOR each byte with 0x05, then hex-encode.
    Used for email, password, and verification code in POST fields.
    """
    return bytes([b ^ 0x05 for b in value.encode("utf-8")]).hex()


# ═══════════════════════════════════════════════════════════════════════════════
# IDENTIFIER GENERATION
# ═══════════════════════════════════════════════════════════════════════════════

def generate_device_id() -> str:
    """
    Generate a 19-digit TikTok-style device ID (snowflake-like).
    TikTok IDs typically start with 7.
    """
    return str(random.randint(7_000_000_000_000_000_000, 7_999_999_999_999_999_999))


def generate_verify_fp() -> str:
    """
    Generate a TikTok-format fingerprint token.
    Example: verify_mpor62i4_fYPSJDn1_q22G_4XRb_9G1F_oIFHE6vCo5nV
    """
    lc = string.ascii_lowercase + string.digits
    mc = string.ascii_letters + string.digits
    return (
        f"verify_{''.join(random.choices(lc, k=8))}"
        f"_{''.join(random.choices(mc, k=8))}"
        f"_{''.join(random.choices(mc, k=4))}"
        f"_{''.join(random.choices(mc, k=4))}"
        f"_{''.join(random.choices(mc, k=4))}"
        f"_{''.join(random.choices(mc, k=12))}"
    )


def generate_tt_csrf_token() -> str:
    """Generate a random tt_csrf_token (32 alphanumeric chars)."""
    return "".join(random.choices(string.ascii_letters + string.digits, k=32))


def generate_tt_chain_token() -> str:
    """Generate a tt_chain_token (base64 of 16 random bytes)."""
    return base64.b64encode(os.urandom(16)).decode()


def compute_hashed_id(email: str) -> str:
    """Compute hashed_id = SHA-256(email) for region/auth_broadcast endpoints."""
    return hashlib.sha256(email.encode("utf-8")).hexdigest()


# ═══════════════════════════════════════════════════════════════════════════════
# USER DATA GENERATION
# ═══════════════════════════════════════════════════════════════════════════════

def generate_user_data() -> dict:
    """
    Generate realistic user data.
    Returns dict with birthday (YYYY-MM-DD) and strong password.
    """
    today = date.today()
    # User aged 18 to 35
    days_back = random.randint(18 * 365, 35 * 365)
    birthday = today - timedelta(days=days_back)

    # Strong password: at least 1 upper, 1 lower, 1 digit, 1 special
    pool = string.ascii_letters + string.digits + "!@#$%&"
    password = (
        random.choice(string.ascii_uppercase)
        + random.choice(string.ascii_lowercase)
        + random.choice(string.digits)
        + random.choice("!@#$%&")
        + "".join(random.choices(pool, k=8))
    )

    return {
        "birthday": birthday.strftime("%Y-%m-%d"),
        "password": password,
    }

def prompt_email() -> str:
    """Prompt user for registration email."""
    while True:
        email = input("Enter email for TikTok registration: ").strip()
        if email and "@" in email:
            return email
        print("Invalid email. Please try again.")


def prompt_verification_code() -> str:
    """Prompt user for the 6-digit verification code from email."""
    while True:
        code = input("Enter the 6-digit verification code from your email: ").strip()
        if re.fullmatch(r"\d{6}", code):
            return code
        print("Invalid code. Enter exactly 6 digits.")


def build_standard_params(device_id: str, user_agent: str) -> dict:
    """
    Standard params for public TikTok APIs
    (age verification, auth_broadcast, store_region, etc.).
    Signature server normalizes browser_platform, os, screen_* to Mac.
    """
    return {
        "WebIdLastTime": int(time.time()),
        "aid": "1988",
        "app_language": "pt-BR",
        "app_name": "tiktok_web",
        "browser_language": "pt-BR",
        "browser_name": "Mozilla",
        "browser_online": "true",
        "browser_platform": "MacIntel",
        "browser_version": user_agent,
        "channel": "tiktok_web",
        "cookie_enabled": "true",
        "device_id": device_id,
        "device_platform": "web_pc",
        "focus_state": "true",
        "from_page": "register",
        "history_len": "4",
        "is_fullscreen": "false",
        "is_page_visible": "true",
        "language": "pt-BR",
        "os": "mac",
        "priority_region": "BR",
        "referer": "",
        "region": "BR",
        "root_referer": "",
        "screen_height": "1080",
        "screen_width": "1920",
        "tz_name": "America/Bahia",
        "webcast_language": "pt-BR",
    }


def build_passport_url_params(device_id: str, verify_fp: str) -> dict:
    """
    URL params for passport endpoints
    (send_code, register_verify_login, user/login).
    """
    return {
        "multi_login": "1",
        "did": device_id,
        "locale": "pt-BR",
        "app_language": "pt",
        "aid": "1459",
        "account_sdk_source": "web",
        "sdk_version": "2.1.12-tiktok",
        "language": "pt-BR",
        "verifyFp": verify_fp,
    }


def build_shark_extra(device_id: str, verify_fp: str, user_agent: str,
                       is_logged_in: bool = False) -> str:
    """
    Build the shark_extra JSON param for passport endpoints.
    Values use Mac/Safari (consistent with the signature server).
    """
    data = {
        "aid": 1459,
        "app_name": "Tik_Tok_Login",
        "channel": "tiktok_web",
        "device_platform": "web_pc",
        "device_id": device_id,
        "region": "BR",
        "priority_region": "",
        "os": "mac",
        "referer": "https://www.tiktok.com/",
        "root_referer": "https://www.tiktok.com/",
        "cookie_enabled": True,
        "screen_width": 1920,
        "screen_height": 1080,
        "browser_language": "pt-BR",
        "browser_platform": "MacIntel",
        "browser_name": "Mozilla",
        "browser_version": user_agent,
        "browser_online": True,
        "verifyFp": verify_fp,
        "app_language": "pt-BR",
        "webcast_language": "pt-BR",
        "tz_name": "America/Bahia",
        "is_page_visible": True,
        "focus_state": True,
        "is_fullscreen": False,
        "history_len": 3,
        "user_is_login": is_logged_in,
        "data_collection_enabled": False,
    }
    return json.dumps(data, separators=(",", ":"))


# ═══════════════════════════════════════════════════════════════════════════════
# COMMON HEADERS
# ═══════════════════════════════════════════════════════════════════════════════

def base_headers(user_agent: str, csrf_token: str = "", origin: str = "https://www.tiktok.com") -> dict:
    """Build base headers for TikTok requests."""
    h = {
        "User-Agent": user_agent,
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
        "Origin": origin,
        "Referer": "https://www.tiktok.com/",
        "sec-fetch-site": "same-site",
        "sec-fetch-mode": "cors",
        "sec-fetch-dest": "empty",
    }
    if csrf_token:
        h["x-tt-passport-csrf-token"] = csrf_token
    return h


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 0 – SESSION INITIALIZATION
# ═══════════════════════════════════════════════════════════════════════════════

def step_init_session(session: Session, user_agent: str) -> tuple[str, str] | None:
    """
    Step 0: GET www.tiktok.com to initialize session cookies.
    Returns (device_id, tt_csrf_token) or None on fatal failure.
    """
    log.info("Step 0: Initializing session (GET www.tiktok.com/)...")
    try:
        resp = session.get(
            "https://www.tiktok.com/",
            headers={
                "User-Agent": user_agent,
                "Accept-Language": "pt-BR,pt;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
            proxies=PROXIES,
            timeout=30,
            impersonate=IMPERSONATE,
        )
        log.info(f"  Main page status: {resp.status_code}")
    except Exception as e:
        log.error(f"  GET www.tiktok.com failed: {e}")
        # Not fatal — continue with locally generated values
        resp = None

    # Extract device_id from page HTML (TikTok embeds it in several formats)
    device_id = None
    if resp is not None:
        html = resp.text
        for pattern in [
            r'"device_id"\s*:\s*"(\d{15,20})"',            # JSON key device_id
            r'"device_id"\s*:\s*(\d{15,20})[,}\s]',
            r'"deviceId"\s*:\s*"(\d{15,20})"',              # camelCase
            r'"deviceId"\s*:\s*(\d{15,20})[,}\s]',
            r'["\']did["\']\s*:\s*["\'](\d{15,20})["\']',   # "did" key
            r'"did"\s*:\s*(\d{15,20})[,}\s]',
            r'device_id=(\d{15,20})[&"\s]',                 # query param
            r'"wid"\s*:\s*"(\d{15,20})"',                   # web id alias
            r'webId["\s]*[:=]["\s]*(\d{15,20})',            # webId
        ]:
            m = re.search(pattern, html)
            if m:
                device_id = m.group(1)
                log.info(f"  device_id extracted from HTML: {device_id}")
                break

    if not device_id:
        device_id = generate_device_id()
        log.info(f"  device_id generated randomly: {device_id}")

    # Extract tt_csrf_token from session cookies
    tt_csrf_token = session.cookies.get("tt_csrf_token")

    if not tt_csrf_token:
        tt_csrf_token = generate_tt_csrf_token()
        session.cookies.update({"tt_csrf_token": tt_csrf_token})
        log.info(f"  tt_csrf_token generated locally: {tt_csrf_token[:12]}...")

    # Ensure tt_chain_token
    if not session.cookies.get("tt_chain_token"):
        session.cookies.update({"tt_chain_token": generate_tt_chain_token()})

    cookie_names = list(session.cookies.keys())
    log.info(f"  Session cookies: {cookie_names}")
    return device_id, tt_csrf_token


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 3 – STORE REGION
# ═══════════════════════════════════════════════════════════════════════════════

def step_store_region(session: Session, std_params: dict,
                       tt_csrf_token: str, user_agent: str) -> bool:
    """
    Step 3: POST /passport/web/store_region/ on 3 domains.
    Sets region (BR) for the passport session.
    """
    log.info("Step 3: Store region × 3 domains...")
    headers = {
        **base_headers(user_agent, csrf_token=tt_csrf_token),
        "Content-Type": "application/x-www-form-urlencoded",
    }

    ok = 0
    for domain in BROADCAST_DOMAINS:
        base = f"https://{domain}/passport/web/store_region/?" + urlencode(std_params)
        signed = get_signed_url(base)
        try:
            r = session.post(
                signed, data={"aid": "1459"},
                headers=headers, proxies=PROXIES, timeout=20, impersonate=IMPERSONATE,
            )
            data = r.json()
            if data.get("message") == "success":
                ok += 1
                region = data.get("data", {}).get("store_region", "?")
                log.info(f"  {domain}: store_region={region}")
            else:
                log.debug(f"  {domain}: {data}")
        except Exception as e:
            log.warning(f"  {domain} store_region error: {e}")

    return ok > 0


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 4 – AGE VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

def step_verify_age(session: Session, std_params: dict, birthday: str,
                     tt_csrf_token: str, user_agent: str) -> bool:
    """
    Step 4: POST /api/v3/register/verification/age/ (requires signature).
    Verifies age eligibility. Sets odin_tt cookie.
    """
    log.info(f"Step 4: Verify age (birthday={birthday})...")
    base = "https://www.tiktok.com/api/v3/register/verification/age/?" + urlencode(std_params)
    signed = get_signed_url(base)

    headers = {
        **base_headers(user_agent, csrf_token=tt_csrf_token),
        "Content-Type": "application/x-www-form-urlencoded",
        "sec-fetch-site": "same-origin",
    }
    form = {
        "fromWeb": "1",
        "source": "web",
        "session_registered": "1",
        "update_birthdate_type": "1",
        "birthday": birthday,
        "tt_csrf_token": tt_csrf_token,
    }
    try:
        r = session.post(
            signed, data=form, headers=headers,
            proxies=PROXIES, timeout=20, impersonate=IMPERSONATE,
        )
        data = r.json()
        if data.get("status_code") == 0:
            log.info(f"  Age verified: is_eligible={data.get('is_eligible')}")
            return True
        log.warning(f"  verify_age resp: {data}")
        return False
    except Exception as e:
        log.error(f"  verify_age exception: {e}")
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 5 – GET PASSPORT DOMAIN
# ═══════════════════════════════════════════════════════════════════════════════

def step_get_passport_domain(session: Session, std_params: dict, email: str,
                               tt_csrf_token: str, user_agent: str) -> str:
    """
    Step 5: POST /passport/web/region/ to get the passport domain.
    Returns e.g. 'web-sg.tiktok.com' (default if all calls fail).
    """
    log.info("Step 5: Getting passport domain...")
    hashed_id = compute_hashed_id(email)
    body = {"hashed_id": hashed_id, "type": "2", "aid": "1459"}
    headers = {
        **base_headers(user_agent, csrf_token=tt_csrf_token),
        "Content-Type": "application/x-www-form-urlencoded",
        "tt-ticket-guard-web-version": "1",
        "tt-ticket-guard-version": "2",
        "tt-ticket-guard-iteration-version": "0",
    }

    passport_domain = "web-sg.tiktok.com"  # safe default
    for domain in BROADCAST_DOMAINS:
        base = f"https://{domain}/passport/web/region/?" + urlencode(std_params)
        signed = get_signed_url(base)
        try:
            r = session.post(
                signed, data=body, headers=headers,
                proxies=PROXIES, timeout=20, impersonate=IMPERSONATE,
            )
            data = r.json()
            if data.get("message") == "success":
                returned = data.get("data", {}).get("domain", "")
                if returned:
                    passport_domain = returned
                log.info(f"  {domain}: passport_domain={passport_domain}")
                break
            log.debug(f"  {domain}: {data}")
        except Exception as e:
            log.warning(f"  {domain} region error: {e}")

    return passport_domain


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 6 – SEND VERIFICATION CODE
# ═══════════════════════════════════════════════════════════════════════════════

def step_send_code(session: Session, passport_domain: str, device_id: str,
                    verify_fp: str, email: str, user_agent: str) -> str | None:
    """
    Step 6: POST /passport/web/email/send_code/ (signed).
    TikTok sends a 6-digit code email to the given address.
    Returns email_ticket (str) or None on failure.
    """
    log.info(f"Step 6: Sending verification code to {email}...")
    shark = build_shark_extra(device_id, verify_fp, user_agent)
    params = {**build_passport_url_params(device_id, verify_fp), "shark_extra": shark}
    base = f"https://{passport_domain}/passport/web/email/send_code/?" + urlencode(params)
    signed = get_signed_url(base)

    headers = {
        **base_headers(user_agent),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    form = {
        "mix_mode": "1",
        "email": encode_field(email),
        "password": "",
        "type": "34",
        "aid": "1459",
        "is_sso": "false",
        "account_sdk_source": "web",
        "region": "BR",
        "language": "pt",
        "locale": "pt-BR",
        "did": device_id,
        "email_logic_type": "2",
        "fixed_mix_mode": "1",
    }
    try:
        r = session.post(
            signed, data=form, headers=headers,
            proxies=PROXIES, timeout=20, impersonate=IMPERSONATE,
        )
        data = r.json()
        if data.get("message") == "success":
            ticket = data.get("data", {}).get("email_ticket", "")
            log.info(f"  Code sent! email_ticket: {ticket[:20]}...")
            return ticket
        log.error(f"  send_code failed: {data}")
        return None
    except Exception as e:
        log.error(f"  send_code exception: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 8 – REGISTER + VERIFY + LOGIN
# ═══════════════════════════════════════════════════════════════════════════════

def step_register_verify_login(session: Session, passport_domain: str,
                                 device_id: str, verify_fp: str,
                                 email: str, code: str, password: str,
                                 birthday: str, user_agent: str) -> dict | None:
    """
    Step 8: POST /passport/web/email/register_verify_login/ (signed).
    Registers, verifies code, and logs in in one call.
    Returns response 'data' dict (session_key, screen_name, sec_user_id) or None on failure.
    """
    log.info("Step 8: Register + verify + login...")
    shark = build_shark_extra(device_id, verify_fp, user_agent)
    params = {**build_passport_url_params(device_id, verify_fp), "shark_extra": shark}
    base = (
        f"https://{passport_domain}/passport/web/email/register_verify_login/?"
        + urlencode(params)
    )
    signed = get_signed_url(base)

    headers = {
        **base_headers(user_agent),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    form = {
        "mix_mode": "1",
        "email": encode_field(email),
        "code": encode_field(code),
        "password": encode_field(password),
        "type": "34",
        "aid": "1459",
        "is_sso": "false",
        "account_sdk_source": "web",
        "region": "BR",
        "language": "pt",
        "locale": "pt-BR",
        "did": device_id,
        "birthday": birthday,
        "email_logic_type": "2",
        "fixed_mix_mode": "1",
    }
    try:
        r = session.post(
            signed, data=form, headers=headers,
            proxies=PROXIES, timeout=30, impersonate=IMPERSONATE,
        )
        data = r.json()
        if data.get("message") == "success":
            user = data.get("data", {})
            log.info(
                f"  Registration OK! screen_name={user.get('screen_name')} "
                f"new_user={user.get('new_user')}"
            )
            return user
        log.error(f"  register_verify_login failed: {data}")
        return None
    except Exception as e:
        log.error(f"  register_verify_login exception: {e}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# STEPS 9 & 11 – AUTH BROADCAST
# ═══════════════════════════════════════════════════════════════════════════════

def step_auth_broadcast(session: Session, std_params: dict, email: str,
                          screen_name: str, sec_user_id: str,
                          passport_domain: str, user_agent: str,
                          pre_path: str = "/passport/web/email/send_code/") -> None:
    """
    Steps 9 and 11: POST /passport/web/auth_broadcast/ on 3 domains.
    Propagates auth state to other TikTok subdomains.
    """
    log.info(f"Auth broadcast (pre_path={pre_path})...")
    hashed_id = compute_hashed_id(email)
    body = {
        "hashed_id": hashed_id,
        "type": "2",
        "pre_path": pre_path,
        "final_domain": passport_domain,
        "screen_name": screen_name,
        "sec_uid": sec_user_id,
        "is_retry": "0",
        "aid": "1459",
    }
    headers = {
        **base_headers(user_agent),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    ok = 0
    for domain in BROADCAST_DOMAINS:
        base = f"https://{domain}/passport/web/auth_broadcast/?" + urlencode(std_params)
        signed = get_signed_url(base)
        try:
            r = session.post(
                signed, data=body, headers=headers,
                proxies=PROXIES, timeout=10, impersonate=IMPERSONATE,
            )
            data = r.json()
            if data.get("message") == "success":
                ok += 1
            else:
                log.debug(f"  {domain}: {data}")
        except Exception as e:
            log.debug(f"  {domain} auth_broadcast error: {e}")
    log.info(f"  auth_broadcast: {ok}/3 OK")


# ═══════════════════════════════════════════════════════════════════════════════
# STEP 10 – RELOGIN
# ═══════════════════════════════════════════════════════════════════════════════

def step_relogin(session: Session, passport_domain: str, device_id: str,
                  verify_fp: str, email: str, password: str,
                  user_agent: str) -> dict | None:
    """
    Step 10: POST /passport/web/user/login/ (signed) — relogin after registration.
    Ensures session cookies (sessionid, etc.) are up to date.
    Returns 'data' dict or None on failure.
    """
    log.info("Step 10: Relogin with email + password...")
    shark = build_shark_extra(device_id, verify_fp, user_agent, is_logged_in=True)
    params = {**build_passport_url_params(device_id, verify_fp), "shark_extra": shark}
    base = f"https://{passport_domain}/passport/web/user/login/?" + urlencode(params)
    signed = get_signed_url(base)

    headers = {
        **base_headers(user_agent),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    form = {
        "mix_mode": "1",
        "username": encode_field(email),
        "email": encode_field(email),
        "password": encode_field(password),
        "aid": "1459",
        "is_sso": "false",
        "account_sdk_source": "web",
        "region": "BR",
        "language": "pt",
        "locale": "pt-BR",
        "did": device_id,
        "fixed_mix_mode": "1",
    }
    try:
        r = session.post(
            signed, data=form, headers=headers,
            proxies=PROXIES, timeout=30, impersonate=IMPERSONATE,
        )
        # Empty body = user already authenticated (registration session still valid)
        if not r.content or not r.text.strip():
            log.info(f"  Relogin: empty response (HTTP {r.status_code}) — session already active.")
            return {}
        data = r.json()
        if data.get("message") == "success":
            user = data.get("data", {})
            log.info(
                f"  Relogin OK! screen_name={user.get('screen_name')} "
                f"new_user={user.get('new_user')}"
            )
            return user
        log.warning(f"  relogin resp: {data}")
        return None
    except Exception as e:
        log.warning(f"  relogin exception: {e}")
        return None



# ═══════════════════════════════════════════════════════════════════════════════
# MAIN ORCHESTRATOR
# ═══════════════════════════════════════════════════════════════════════════════

def create_account(email: str) -> bool:
    """
    Run the full TikTok account creation flow for the given email.
    Returns True on success (account saved to accounts.txt), False otherwise.
    """
    log.info(f"\n{'='*60}")
    log.info(f"Creating TikTok account for: {email}")
    log.info(f"{'='*60}")

    # User data
    user_data = generate_user_data()
    birthday = user_data["birthday"]
    password = user_data["password"]
    log.info(f"Birthday: {birthday} | Password: {password}")

    # Session identifiers
    verify_fp = generate_verify_fp()
    log.info(f"verifyFp: {verify_fp}")

    # User-Agent from signature server (Safari/Mac)
    user_agent = get_sig_user_agent()
    log.info(f"User-Agent: {user_agent[:60]}...")

    # Create curl_cffi session with proxy
    session = Session()

    # ── Seed signature server cookies (consistent ttwid + msToken) ─
    log.info("Seeding session with signature server cookies...")
    sig_csrf = seed_session_from_sig_server(session)

    # ── Step 0: Init session ─────────────────────────────────────────
    result = step_init_session(session, user_agent)
    if not result:
        log.error("Fatal error initializing session.")
        return False
    device_id, tt_csrf_token = result

    # Prefer tt_csrf_token from sig server when available
    if sig_csrf:
        tt_csrf_token = sig_csrf
        session.cookies.update({"tt_csrf_token": sig_csrf})

    # Standard params reused across multiple calls
    std_params = build_standard_params(device_id, user_agent)

    # ── Step 3: Store region ───────────────────────────────────────────────
    step_store_region(session, std_params, tt_csrf_token, user_agent)
    time.sleep(random.uniform(1.5, 2.5))

    # ── Step 4: Verify age ────────────────────────────────────────────
    age_ok = step_verify_age(session, std_params, birthday, tt_csrf_token, user_agent)
    if not age_ok:
        log.warning("Age verification failed — continuing anyway.")
    time.sleep(random.uniform(1.5, 2.5))

    # ── Step 5: Get passport domain ──────────────────────────────────
    passport_domain = step_get_passport_domain(
        session, std_params, email, tt_csrf_token, user_agent
    )
    log.info(f"Passport domain: {passport_domain}")
    time.sleep(random.uniform(1.5, 2.5))

    # ── Step 6: Send verification code ───────────────────────────────
    email_ticket = step_send_code(
        session, passport_domain, device_id, verify_fp, email, user_agent
    )
    if not email_ticket:
        log.error("Failed to send verification code.")
        return False

    # ── Step 7: Verification code from user input ───────────────────────────
    log.info("Step 7: Enter the verification code sent to your email.")
    code = prompt_verification_code()

    time.sleep(random.uniform(1.0, 2.0))

    # ── Step 8: Register + verify + login ──────────────────────────────
    user_info = step_register_verify_login(
        session, passport_domain, device_id, verify_fp,
        email, code, password, birthday, user_agent,
    )
    if not user_info:
        log.error("Registration failed.")
        return False

    screen_name = user_info.get("screen_name", "")
    sec_user_id = user_info.get("sec_user_id", "") or user_info.get("sec_old_user_id", "")
    session_key_reg = user_info.get("session_key", "")
    user_id_str = str(user_info.get("user_id_str") or user_info.get("user_id") or "")

    time.sleep(random.uniform(2.0, 3.5))

    # ── Step 9: Auth broadcast (post-register) ──────────────────────────────
    step_auth_broadcast(
        session, std_params, email, screen_name, sec_user_id,
        passport_domain, user_agent,
        pre_path="/passport/web/email/send_code/",
    )
    time.sleep(random.uniform(2.0, 3.0))

    # ── Step 10: Relogin ───────────────────────────────────────────────────
    relogin_data = step_relogin(
        session, passport_domain, device_id, verify_fp, email, password, user_agent
    )
    if relogin_data:
        screen_name = relogin_data.get("screen_name", screen_name)
        sec_user_id = relogin_data.get("sec_user_id", sec_user_id)
        if not user_id_str:
            user_id_str = str(relogin_data.get("user_id_str") or relogin_data.get("user_id") or "")

    time.sleep(random.uniform(2.0, 3.0))

    # ── Step 11: Auth broadcast (post-relogin) ──────────────────────────────
    if relogin_data:
        step_auth_broadcast(
            session, std_params, email, screen_name, sec_user_id,
            passport_domain, user_agent,
            pre_path="/passport/web/user/login/",
        )
    time.sleep(random.uniform(2.0, 3.5))

    # ── Extract sessionid ───────────────────────────────────────────────────
    sessionid = session.cookies.get("sessionid")
    if not sessionid and relogin_data:
        sessionid = relogin_data.get("session_key", "")
    if not sessionid:
        sessionid = session_key_reg

    if not (screen_name and sessionid):
        log.error(f"Insufficient data to save: screen_name={screen_name!r} sessionid={sessionid!r}")
        return False

    # ── Save account (username:password:email:sessionid) ────────────────
    account_line = f"{screen_name}:{password}:{email}:{sessionid}"
    with open(ACCOUNTS_FILE, "a", encoding="utf-8") as f:
        f.write(account_line + "\n")
    log.info(f"\n✅ Account created and saved: {screen_name}:{email}:{sessionid[:12]}...")
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    """
    Entry point.
    One run: prompt for email and verification code, one TikTok account attempt.
    """
    log.info("TikTok Account Creator Bot starting...")

    if not setup_signature_server():
        log.error("Could not start signature server. Aborting.")
        sys.exit(1)

    try:
        email = prompt_email()
        success = create_account(email)

        if not success:
            with open(FAILED_ACCOUNTS_FILE, "a", encoding="utf-8") as f:
                f.write(f"{email}:creation_failed\n")
            log.error("Account creation failed.")
            sys.exit(1)

    finally:
        stop_signature_server()


if __name__ == "__main__":
    main()
