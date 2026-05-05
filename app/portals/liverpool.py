from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
import time
import os
import re
from urllib.parse import urlparse

class LiverpoolPortal:

    def __init__(self):
        self.url = "https://entrada-unica.liverpool.com.mx/merchandise/users"
        self.email, self.password = self._get_portal_credentials()

    def _load_local_env(self, env_path=".env"):
        if not os.path.exists(env_path):
            return
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = value
        except Exception as e:
            print(f"Failed to read .env file: {e}")

    def _get_portal_credentials(self):
        self._load_local_env()
        email = os.getenv("PORTAL_EMAIL")
        password = os.getenv("PORTAL_PASSWORD")
        if not email or not password:
            raise ValueError("Missing PORTAL_EMAIL or PORTAL_PASSWORD in .env")
        return email, password

    def run(self):
        self._load_local_env()
        cdp_url = (os.getenv("PLAYWRIGHT_CDP_URL") or "").strip()
        # Reuse a real Chrome profile so SSO / cross-domain cookies from a prior manual login survive.
        # Set PLAYWRIGHT_USER_DATA_DIR to e.g. C:\playwright-liverpool-profile (create empty folder first).
        user_data_dir = (os.getenv("PLAYWRIGHT_USER_DATA_DIR") or "").strip()
        channel = (os.getenv("PLAYWRIGHT_CHANNEL") or "").strip() or None

        # Fewer "automation" fingerprints — some IdPs show extra auth only for WebDriver browsers.
        _chromium_hardening = {
            "args": [
                "--disable-blink-features=AutomationControlled",
            ],
            "ignore_default_args": ["--enable-automation"],
        }

        with sync_playwright() as p:
            context = None
            browser = None
            context_owned_by_bot = True
            try:
                if cdp_url:
                    print(f"Connecting to existing Chrome over CDP: {cdp_url}")
                    browser = p.chromium.connect_over_cdp(cdp_url, timeout=30000)
                    if browser.contexts:
                        context = browser.contexts[0]
                        context_owned_by_bot = False
                    else:
                        context = browser.new_context(accept_downloads=True, locale="es-MX")
                    page = context.new_page()
                elif user_data_dir:
                    print(f"Using persistent browser profile: {user_data_dir}")
                    pc_kwargs = {
                        "headless": False,
                        "accept_downloads": True,
                        "locale": "es-MX",
                        **_chromium_hardening,
                    }
                    if channel:
                        pc_kwargs["channel"] = channel
                    context = p.chromium.launch_persistent_context(user_data_dir, **pc_kwargs)
                    page = context.pages[0] if context.pages else context.new_page()
                else:
                    launch_kwargs = {"headless": False, **_chromium_hardening}
                    if channel:
                        launch_kwargs["channel"] = channel
                    browser = p.chromium.launch(**launch_kwargs)
                    context = browser.new_context(accept_downloads=True, locale="es-MX")
                    page = context.new_page()

                try:
                    context.add_init_script(
                        "try { Object.defineProperty(navigator, 'webdriver', { get: () => undefined }); } catch (e) {}"
                    )
                except Exception:
                    pass

                page.goto(self.url)
                self.wait_until_site_ready(page)
                if self._has_active_session(page):
                    print("Session already active — skipping login and 2FA.")
                else:
                    self.login(page)
                    self.handle_2fa(page)
                self.wait_until_home_ready(page)
                sidebar_opened = self.open_comercial_sidebar(page)
                if not sidebar_opened:
                    print("Comercial click did not open sidebar, retrying once...")
                    page.wait_for_timeout(2000)
                    sidebar_opened = self.open_comercial_sidebar(page)
                if not sidebar_opened:
                    raise TimeoutError("Comercial module did not open; sidebar not available")
                report_opened = self.open_daily_sales_report(page, context)
                if not report_opened:
                    print("Report flow not completed automatically. Keeping browser open for manual navigation.")
                else:
                    print("Report flow done successfully.")
                print("Keeping browser alive for 180 seconds...")
                try:
                    page.wait_for_timeout(180000)
                except Exception as e:
                    print(f"Browser closed while waiting: {e}")
            finally:
                if context and context_owned_by_bot:
                    context.close()
                if browser:
                    browser.close()
            # self.download_report(page)
    def wait_until_site_ready(self, page, max_retries=25):
        for i in range(max_retries):
            print(f"Checking site status... ({i + 1}/{max_retries})")
            if page.is_closed():
                raise RuntimeError("Browser page was closed while waiting for site readiness")

            is_maintenance = False

            try:
                # 1) Main page maintenance text
                if page.locator("body").inner_text().lower().find("sentimos") != -1:
                    is_maintenance = True

                # 2) Also check iframes (maintenance screen is often rendered there)
                for frame in page.frames:
                    try:
                        content = frame.locator("body").inner_text().lower()
                        if "sentimos" in content:
                            is_maintenance = True
                            break
                    except:
                        continue

            except Exception as e:
                if "has been closed" in str(e).lower():
                    raise RuntimeError("Page/context/browser was closed during readiness check") from e
                print("DOM not ready yet:", e)
                time.sleep(2)
                continue

            if is_maintenance:
                print("Still in maintenance page")

                try:
                    clicked = False
                    # Try on main page first (button/link/span text)
                    regresar_candidates = [
                        page.get_by_role("button", name="Regresar"),
                        page.get_by_role("link", name="Regresar"),
                        page.get_by_text("Regresar", exact=True),
                    ]

                    for locator in regresar_candidates:
                        if locator.count() > 0:
                            locator.first.click(timeout=5000, force=True)
                            print("Clicked Regresar on main page")
                            clicked = True
                            break

                    # If not found, try each frame
                    if not clicked:
                        for frame in page.frames:
                            try:
                                frame_candidates = [
                                    frame.get_by_role("button", name="Regresar"),
                                    frame.get_by_role("link", name="Regresar"),
                                    frame.get_by_text("Regresar", exact=True),
                                ]
                                for locator in frame_candidates:
                                    if locator.count() > 0:
                                        locator.first.click(timeout=5000, force=True)
                                        print("Clicked Regresar in iframe")
                                        clicked = True
                                        break
                                if clicked:
                                    break
                            except:
                                continue
                except Exception as e:
                    print("Button click failed:", e)

                # Give the app a chance to route to login
                try:
                    page.wait_for_timeout(3000)
                    if self._is_login_page(page):
                        print("Navigated back to login page")
                        return
                except:
                    pass

                try:
                    page.reload()
                except:
                    pass

                page.wait_for_timeout(3000)

            else:
                # Treat as ready when maintenance screen is gone and login UI/url is available.
                if self._is_login_page(page):
                    print("Site is ready (login page detected)")
                    return
                # Persistent profile: often already past login — do not wait for a login form forever.
                if self._has_active_session(page):
                    print("Site is ready (existing session / portal shell detected)")
                    return
                # Persistent session: page may still be painting; not login, not maintenance.
                try:
                    u = page.url.lower()
                    if (
                        i >= 4
                        and "login-entradaunica" not in u
                        and "entrada-unica" in u
                        and "/merchandise" in u
                        and not self._is_login_page(page)
                    ):
                        print(
                            "No maintenance and no login form on merchandise URL — treating as logged-in load."
                        )
                        return
                except Exception:
                    pass
                print("Not maintenance yet login page still loading. Waiting...")
                try:
                    page.wait_for_timeout(2000)
                except:
                    pass

        raise TimeoutError("Login page did not become ready after max retries")


    def _find_login_context(self, page):
        contexts = [page] + list(page.frames)
        for ctx in contexts:
            try:
                email = self._email_input_locator(ctx)
                password = self._password_input_locator(ctx)
                if email.count() > 0 and password.count() > 0:
                    return ctx
            except:
                continue
        return None

    def _email_input_locator(self, ctx):
        candidates = [
            ctx.locator(
                'input[name="email"], input[type="email"], input[id*="email"], input[name*="user"], input[id*="user"]'
            ),
            ctx.locator(
                'input[placeholder*="Correo"], input[placeholder*="correo"], input[placeholder*="mail"], input[type="text"]'
            ),
            ctx.get_by_label(re.compile(r"correo|email", re.IGNORECASE)),
            ctx.get_by_placeholder(re.compile(r"correo|email|mail", re.IGNORECASE)),
        ]
        for locator in candidates:
            if locator.count() > 0:
                return locator
        return ctx.locator("input[placeholder*='Correo']")

    def _password_input_locator(self, ctx):
        candidates = [
            ctx.locator('input[name="password"], input[type="password"], input[id*="password"], input[id*="pass"]'),
            ctx.locator('input[placeholder*="Contraseña"], input[placeholder*="contras"], input[type="password"]'),
            ctx.get_by_label(re.compile(r"contrase|password|clave", re.IGNORECASE)),
            ctx.get_by_placeholder(re.compile(r"contrase|password|clave", re.IGNORECASE)),
        ]
        for locator in candidates:
            if locator.count() > 0:
                return locator
        return ctx.locator("input[type='password']")

    def _is_login_page(self, page):
        # URL alone is not reliable because maintenance page can keep the same URL.
        if self._find_login_context(page):
            return True

        contexts = [page] + list(page.frames)
        for ctx in contexts:
            try:
                login_button = [
                    ctx.locator('button[type="submit"]'),
                    ctx.get_by_role("button", name="Ingresar"),
                    ctx.get_by_role("button", name="Iniciar sesión"),
                    ctx.get_by_role("button", name="Iniciar sesion"),
                ]
                for locator in login_button:
                    if locator.count() > 0:
                        return True
            except:
                continue
        return False

    def _has_active_session(self, page):
        """True when cookies/session already opened the portal (no email/password form)."""
        if self._is_login_page(page):
            return False
        try:
            u = page.url.lower()
        except Exception:
            return False
        if "login-entradaunica" in u or "/u/login" in u:
            return False
        if "/merchandise/app" in u or "/home" in u:
            return True
        try:
            if page.get_by_text("Comercial", exact=True).count() > 0:
                return True
            if page.locator("text=/Buenas\\s+/i").count() > 0:
                return True
            if page.get_by_text(re.compile(r"Reportes\s+comerciales", re.I)).count() > 0:
                return True
            if page.get_by_text("Inicio", exact=True).count() > 0 and page.locator(
                "a[href='/merchandise-reports/app/sells-and-inventories']"
            ).count() > 0:
                return True
        except Exception:
            pass
        return False

    def _report_cookie_scope(self, url_hint=None):
        configured_url = (os.getenv("REPORT_COOKIE_URL") or "").strip()
        configured_domain = (os.getenv("REPORT_COOKIE_DOMAIN") or "").strip()
        raw_url = configured_url or (url_hint or "").strip()

        if raw_url and not raw_url.lower().startswith(("http://", "https://")):
            raw_url = "https://" + raw_url.lstrip(".")

        if raw_url:
            parsed = urlparse(raw_url)
            if parsed.scheme and parsed.netloc:
                return {"url": f"{parsed.scheme}://{parsed.netloc}/"}, parsed.netloc

        if configured_domain:
            domain = configured_domain
            if domain.lower().startswith(("http://", "https://")):
                domain = urlparse(domain).netloc
            return {"domain": domain, "path": "/"}, domain.lstrip(".")

        return None, None

    def _add_report_session_cookies(self, context, url_hint=None):
        """Inject manually captured report-domain session cookies when configured."""
        if not context:
            return False

        values = {
            "JSESSIONID": (os.getenv("REPORT_JSESSIONID") or os.getenv("JSESSIONID") or "").strip(),
            "JSESSIONMARKID": (
                os.getenv("REPORT_JSESSIONMARKID") or os.getenv("JSESSIONMARKID") or ""
            ).strip(),
        }
        values = {name: value for name, value in values.items() if value}
        if not values:
            return False

        scope, host = self._report_cookie_scope(url_hint)
        if not scope:
            print(
                "Report cookies are configured, but REPORT_COOKIE_URL or REPORT_COOKIE_DOMAIN is missing."
            )
            return False

        same_site_raw = (os.getenv("REPORT_COOKIE_SAMESITE") or "").strip().lower()
        same_site = {"lax": "Lax", "strict": "Strict", "none": "None"}.get(same_site_raw)
        http_only = (os.getenv("REPORT_COOKIE_HTTPONLY") or "").strip().lower() in ("1", "true", "yes")
        cookies = []
        for name, value in values.items():
            cookie = {
                "name": name,
                "value": value,
                **scope,
                "secure": True,
            }
            if http_only:
                cookie["httpOnly"] = True
            if same_site:
                cookie["sameSite"] = same_site
            cookies.append(cookie)

        try:
            context.add_cookies(cookies)
            print(f"Injected report cookies for {host}: {', '.join(values.keys())}")
            return True
        except Exception as e:
            print(f"Failed to inject report cookies: {e}")
            return False

    def _report_url_hint_from_target(self, target):
        try:
            href = target.evaluate(
                """(el) => {
                  const link = el.closest('a[href]');
                  return link?.href || el.href || el.dataset?.url || el.dataset?.href || '';
                }"""
            )
            if href:
                return href
        except Exception:
            pass
        try:
            return target.get_attribute("href", timeout=2000)
        except Exception:
            return None

    def login(self, page):
        login_ctx = None
        for _ in range(15):
            login_ctx = self._find_login_context(page)
            if login_ctx:
                break
            page.wait_for_timeout(1000)

        if not login_ctx:
            raise TimeoutError("Login form not found in main page or iframes")

        email_input = self._email_input_locator(login_ctx).first
        password_input = self._password_input_locator(login_ctx).first

        email_input.click()
        email_input.type(self.email, delay=100)
        password_input.click()
        password_input.type(self.password, delay=100)
        login_ctx.wait_for_timeout(300)

        submit_candidates = [
            login_ctx.locator('button[type="submit"]'),
            login_ctx.locator("button:has-text('Iniciar sesión')"),
            login_ctx.locator("button:has-text('Iniciar sesion')"),
            login_ctx.get_by_role("button", name="Ingresar"),
            login_ctx.get_by_role("button", name="Iniciar sesión"),
            login_ctx.get_by_text("Iniciar sesión", exact=True),
        ]
        clicked = False
        for locator in submit_candidates:
            try:
                if locator.count() > 0:
                    locator.first.wait_for(state="visible", timeout=3000)
                    locator.first.click(timeout=5000)
                    clicked = True
                    print("Clicked login submit button")
                    break
            except:
                continue

        if not clicked:
            try:
                # Fallback: many login forms submit on Enter from password field.
                password_input.press("Enter")
                clicked = True
                print("Submitted login form via Enter key")
            except:
                pass

        if not clicked:
            raise TimeoutError("Login submit button not found")

    def handle_2fa(self, page, appear_timeout_ms=120000, submit_timeout_ms=300000):
        print("2FA manual mode enabled.")
        print("Please enter the 2FA code in the browser manually.")
        print("Waiting for 2FA input screen...")

        code_selector = (
            'input[name="code"], input[name*="otp"], input[id*="otp"], '
            'input[id*="code"], input[autocomplete="one-time-code"]'
        )

        # 1) Wait until 2FA input actually appears.
        start = time.time()
        seen_code_input = False
        while (time.time() - start) * 1000 < appear_timeout_ms:
            try:
                if page.is_closed():
                    return
                code_inputs = page.locator(code_selector)
                if code_inputs.count() > 0:
                    seen_code_input = True
                    break
            except:
                pass
            page.wait_for_timeout(1000)

        if seen_code_input:
            print("2FA input detected. Waiting for user submit (Enter/Confirm)...")
        else:
            print("2FA input not detected directly. Waiting for post-login transition...")

        # 2) Wait for the user to submit 2FA and page to transition.
        start = time.time()
        while (time.time() - start) * 1000 < submit_timeout_ms:
            try:
                if page.is_closed():
                    return

                url = page.url.lower()
                if "home" in url or "/merchandise/app" in url:
                    print("2FA submitted successfully. Home detected.")
                    return

                # If input appeared before and then disappears, submission likely happened.
                if seen_code_input and page.locator(code_selector).count() == 0:
                    print("2FA input disappeared after submission.")
                    return
            except:
                pass
            page.wait_for_timeout(1000)

        raise TimeoutError("2FA was not submitted (or transition not detected) within wait time")

    def wait_until_home_ready(self, page, timeout_ms=120000):
        print("Waiting for home page after 2FA...")
        start = time.time()
        while (time.time() - start) * 1000 < timeout_ms:
            try:
                if page.is_closed():
                    raise RuntimeError("Page was closed before home page became ready")
                url = page.url.lower()
                # After 2FA, app may land on /home or /merchandise/app (Comercial shell).
                on_home_shell = "home" in url or "/merchandise/app" in url
                greeting = page.locator(
                    "text=/Buenas\\s+(Noches|Tardes|Días)/i"
                )
                if on_home_shell and (greeting.count() > 0 or page.get_by_text("Entrada", exact=False).count() > 0):
                    print("Home page detected.")
                    return
                # Already inside Comercial app with sidebar / tiles (persistent session).
                if self._has_active_session(page) and (
                    "/merchandise/app" in url
                    or "/home" in url
                    or page.get_by_text("Comercial", exact=True).count() > 0
                ):
                    print("Portal shell ready (session already on app/home).")
                    return
            except:
                pass
            page.wait_for_timeout(1000)
        raise TimeoutError("Home page did not load after 2FA")

    def open_comercial_sidebar(self, page):
        print("Opening Comercial module...")

        clicked = False

        # 1) Playwright: exact label "Comercial" (not paragraph word "comercial") — first in DOM order.
        try:
            label = page.get_by_text("Comercial", exact=True).first
            if label.count() > 0:
                label.wait_for(state="visible", timeout=10000)
                label.scroll_into_view_if_needed()
                # Prefer the module card: ancestor that contains the Co icon (svg) like in DevTools.
                card = label.locator(
                    "xpath=ancestor::*[.//svg][position()<=6]"
                ).first
                if card.count() > 0:
                    card.click(timeout=8000, force=True)
                    clicked = True
                    print("Clicked Comercial module card (from exact label + svg ancestor)")
                else:
                    label.click(timeout=8000, force=True)
                    clicked = True
                    print("Clicked Comercial label (exact match)")
        except Exception as e:
            print(f"Playwright Comercial click failed: {e}")

        # 2) DOM: first *module* tile — label text is exactly "Comercial", contains svg; document order.
        if not clicked:
            try:
                clicked = page.evaluate(
                    """
                    () => {
                      const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();

                      const isModuleLabel = (el) => {
                        if (!el || !el.textContent) return false;
                        if (norm(el.textContent) !== 'Comercial') return false;
                        const r = el.getBoundingClientRect();
                        if (r.width < 10 || r.height < 10) return false;
                        const cs = window.getComputedStyle(el);
                        if (cs.visibility === 'hidden' || cs.display === 'none') return false;
                        return true;
                      };

                      const labels = Array.from(document.querySelectorAll('div, span, p'))
                        .filter(isModuleLabel);

                      if (!labels.length) return false;

                      const first = labels[0];
                      let card = first.closest('div');
                      while (card && !card.querySelector('svg')) {
                        card = card.parentElement?.closest('div') || null;
                      }
                      if (!card) {
                        card = first.parentElement;
                      }
                      while (card && card !== document.body) {
                        const r = card.getBoundingClientRect();
                        const cs = window.getComputedStyle(card);
                        const hasSvg = !!card.querySelector('svg');
                        const looksLikeTile =
                          hasSvg &&
                          r.width > 80 &&
                          r.height > 80 &&
                          r.width < 600 &&
                          cs.cursor === 'pointer';
                        if (looksLikeTile) {
                          card.scrollIntoView({ block: 'center', inline: 'center' });
                          card.click();
                          return true;
                        }
                        card = card.parentElement;
                      }

                      const svg = first.closest('div')?.querySelector('svg')
                        || first.parentElement?.querySelector('svg');
                      if (svg) {
                        svg.scrollIntoView({ block: 'center', inline: 'center' });
                        svg.click();
                        return true;
                      }
                      first.click();
                      return true;
                    }
                    """
                )
                if clicked:
                    print("Clicked Comercial via DOM (first exact 'Comercial' label + card/svg)")
            except Exception as e:
                print(f"DOM Comercial click failed: {e}")

        # 3) Coordinate fallback: center of first label-only "Comercial" node (module), not long paragraphs.
        if not clicked:
            try:
                point = page.evaluate(
                    """
                    () => {
                      const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                      const labels = Array.from(document.querySelectorAll('div, span, p')).filter(
                        (el) => norm(el.textContent) === 'Comercial'
                      );
                      if (!labels.length) return null;
                      const first = labels[0];
                      let node = first;
                      for (let i = 0; i < 8 && node; i++) {
                        const r = node.getBoundingClientRect();
                        const cs = window.getComputedStyle(node);
                        if (r.width >= 120 && r.height >= 80 && cs.cursor === 'pointer') {
                          return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                        }
                        node = node.parentElement;
                      }
                      const r = first.getBoundingClientRect();
                      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                    }
                    """
                )
                if point and point.get("x") is not None:
                    page.mouse.click(point["x"], point["y"], delay=50)
                    clicked = True
                    print("Clicked Comercial via coordinate fallback (first exact label)")
            except Exception as e:
                print(f"Coordinate fallback failed: {e}")

        if not clicked:
            print("Could not find/click Comercial card. Keeping browser open for manual action.")
            return False

        print("Waiting for sidebar to appear...")
        sidebar_candidates = [
            page.locator("aside"),
            page.locator("nav"),
            page.locator("div.sidebar"),
            page.locator("div[class*='sidebar']"),
            page.locator("text=Inicio"),
            page.locator("text=Reportes"),
        ]

        start = time.time()
        while (time.time() - start) * 1000 < 30000:
            try:
                for locator in sidebar_candidates:
                    if locator.count() > 0 and locator.first.is_visible():
                        print("Sidebar opened successfully")
                        return True
            except:
                pass
            page.wait_for_timeout(1000)

        print("Comercial was clicked, but sidebar was not detected. Keeping browser open.")
        return False

    def _sidebar_container(self, page, timeout_ms=20000):
        """Narrow to the real app sidebar (contains menu labels), not any random nav."""
        deadline = time.time() + timeout_ms / 1000.0
        while time.time() < deadline:
            for base in [
                "aside",
                "nav",
                "[class*='sidebar']",
                "[class*='Sidebar']",
            ]:
                try:
                    cand = page.locator(base).filter(
                        has=page.get_by_text(re.compile(r"Reportes\s+comerciales", re.IGNORECASE))
                    )
                    if cand.count() > 0 and cand.first.is_visible():
                        return cand.first
                except Exception:
                    continue
            page.wait_for_timeout(400)
        return page.locator("aside, nav, div[class*='sidebar']").first

    def _click_sidebar_label(self, sidebar, label: str, exact: bool = True) -> bool:
        """Click a sidebar row by visible text; try role, locator chain, then DOM."""
        candidates = []
        if exact:
            candidates.append(sidebar.get_by_text(label, exact=True))
        else:
            candidates.append(sidebar.get_by_text(re.compile(re.escape(label), re.IGNORECASE)))
        candidates.extend(
            [
                sidebar.get_by_role("button", name=re.compile(re.escape(label), re.IGNORECASE)),
                sidebar.get_by_role("link", name=re.compile(re.escape(label), re.IGNORECASE)),
                sidebar.get_by_role("menuitem", name=re.compile(re.escape(label), re.IGNORECASE)),
                sidebar.locator(f"a:has-text('{label}')"),
                sidebar.locator(f"li:has-text('{label}')"),
                sidebar.locator(f"div:has-text('{label}')"),
            ]
        )
        for loc in candidates:
            try:
                if loc.count() > 0:
                    el = loc.first
                    el.wait_for(state="visible", timeout=8000)
                    el.scroll_into_view_if_needed()
                    el.click(timeout=8000, force=True)
                    return True
            except Exception:
                continue
        try:
            ok = sidebar.evaluate(
                """(root, args) => {
                  const label = args.label;
                  const exact = args.exact;
                  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                  const match = (t) => {
                    if (!t) return false;
                    const n = norm(t);
                    const L = label.trim();
                    if (exact) return n === L;
                    const nl = n.toLowerCase();
                    const ll = L.toLowerCase();
                    return nl === ll || nl.includes(ll);
                  };
                  const nodes = Array.from(root.querySelectorAll('a, button, li, div, span'));
                  const hit = nodes.find((el) => match(el.textContent));
                  if (!hit) return false;
                  let row = hit.closest('li, a, button, [role="button"], [role="menuitem"]') || hit;
                  row.scrollIntoView({ block: 'center', inline: 'center' });
                  row.click();
                  return true;
                }""",
                {"label": label, "exact": exact},
            )
            return bool(ok)
        except Exception:
            return False

    def _open_ventas_diarias_target(self, page, context):
        """Click Ventas Diarias; many report UIs open a new window — SSO cookies apply there."""
        diarias_candidates = [
            page.get_by_text("Ventas Diarias", exact=True),
            page.locator("a:has-text('Ventas Diarias')"),
            page.locator("[role='button']:has-text('Ventas Diarias')"),
            page.locator("div:has-text('Ventas Diarias')"),
            page.get_by_role("link", name=re.compile(r"Ventas\s+Diarias", re.I)),
            page.get_by_role("button", name=re.compile(r"Ventas\s+Diarias", re.I)),
            page.locator("text=/Ventas\\s+Diarias/i"),
        ]
        target = None
        for locator in diarias_candidates:
            try:
                if locator.count() > 0:
                    target = locator.first
                    break
            except Exception:
                continue
        if target is None:
            return page, False

        report_url_hint = self._report_url_hint_from_target(target)
        cookies_injected_before_click = self._add_report_session_cookies(context, report_url_hint)

        # Prefer popup/context page events: cross-domain report often uses
        # window.open / target=_blank and needs the same browser context cookies.
        try:
            popup_waiter = context.expect_page if context else page.expect_popup
            with popup_waiter(timeout=25000) as popup_info:
                target.scroll_into_view_if_needed()
                target.click(timeout=10000, force=True)
            report_page = popup_info.value
            report_page.wait_for_load_state("domcontentloaded", timeout=90000)
            if not cookies_injected_before_click and self._add_report_session_cookies(context, report_page.url):
                report_page.reload(wait_until="domcontentloaded", timeout=90000)
            print(f"Ventas Diarias opened new tab/window: {report_page.url[:100]}...")
            return report_page, True
        except PlaywrightTimeout:
            print("No popup event within 25s (click likely already ran — same tab or slow window).")
        except Exception as e:
            print(f"Ventas Diarias click/popup error: {e}")
            try:
                ok = page.evaluate(
                    """() => {
                  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                  const want = 'ventas diarias';
                  const cards = Array.from(document.querySelectorAll('a, button, div, [role="button"]'));
                  const hit = cards.find((el) => norm(el.textContent).toLowerCase() === want);
                  if (!hit) return false;
                  hit.scrollIntoView({ block: 'center', inline: 'center' });
                  hit.click();
                  return true;
                }"""
                )
                if not ok:
                    return page, False
            except Exception:
                return page, False

        try:
            page.wait_for_load_state("domcontentloaded", timeout=90000)
        except Exception:
            pass

        if context and len(context.pages) > 1:
            try:
                report_page = context.pages[-1]
                if report_page != page:
                    report_page.wait_for_load_state("domcontentloaded", timeout=60000)
                    if not cookies_injected_before_click and self._add_report_session_cookies(context, report_page.url):
                        report_page.reload(wait_until="domcontentloaded", timeout=90000)
                    print(f"Using newest browser tab: {report_page.url[:100]}...")
                    return report_page, True
            except Exception:
                pass

        return page, True

    def open_daily_sales_report(self, page, context=None):
        print("Opening report path: Reportes comerciales -> Ventas e inventarios -> Ventas Diarias")

        sells_href = "/merchandise-reports/app/sells-and-inventories"
        # Use page-wide locators: sidebar may not be inside the element returned by _sidebar_container.
        reportes_link = page.locator(f"a[href='{sells_href}']").filter(
            has_text=re.compile(r"Reportes\s+comerciales", re.I)
        )
        ventas_link = page.locator(f"a[href='{sells_href}']").filter(
            has_text=re.compile(r"Ventas\s+e\s+inventarios", re.I)
        )

        # Sidebar links often mount after layout; wait until the parent row anchor exists.
        links_ready = False
        for _ in range(80):
            try:
                if reportes_link.count() > 0 and reportes_link.first.is_visible():
                    links_ready = True
                    break
            except Exception:
                pass
            page.wait_for_timeout(400)
        if not links_ready:
            print("Sidebar report links were not ready in time (Reportes comerciales row)")
            return False

        # Step 1: parent row — "Reportes comerciales" (same href as child; expands / navigates)
        reportes_clicked = False
        try:
            reportes_link.first.scroll_into_view_if_needed()
            reportes_link.first.click(timeout=10000, force=True)
            reportes_clicked = True
        except Exception:
            pass
        if not reportes_clicked:
            try:
                ok = page.evaluate(
                    """() => {
                      const href = '/merchandise-reports/app/sells-and-inventories';
                      const links = Array.from(document.querySelectorAll(`a[href="${href}"]`));
                      const row = links.find((a) => /Reportes\\s+comerciales/i.test(a.innerText || ''));
                      if (!row) return false;
                      row.scrollIntoView({ block: 'center', inline: 'center' });
                      row.click();
                      return true;
                    }"""
                )
                reportes_clicked = bool(ok)
            except Exception:
                pass
        if not reportes_clicked:
            print("Could not click Reportes comerciales")
            return False
        print("Clicked Reportes comerciales")
        page.wait_for_timeout(500)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(1500)

        # Step 2: nested row — "Ventas e inventarios" (second <a> with same href in your HTML)
        inventarios_ok = False
        for attempt in range(10):
            try:
                if ventas_link.count() > 0:
                    ventas_link.first.scroll_into_view_if_needed()
                    ventas_link.first.wait_for(state="visible", timeout=8000)
                    ventas_link.first.click(timeout=10000, force=True)
                    inventarios_ok = True
                    print("Clicked Ventas e inventarios")
                    break
            except Exception:
                pass
            if inventarios_ok:
                break
            try:
                ok = page.evaluate(
                    """() => {
                      const href = '/merchandise-reports/app/sells-and-inventories';
                      const links = Array.from(document.querySelectorAll(`a[href="${href}"]`));
                      const row = links.find((a) => /Ventas\\s+e\\s+inventarios/i.test(a.innerText || ''));
                      if (!row) return false;
                      row.scrollIntoView({ block: 'center', inline: 'center' });
                      row.click();
                      return true;
                    }"""
                )
                if ok:
                    inventarios_ok = True
                    print("Clicked Ventas e inventarios (DOM)")
                    break
            except Exception:
                pass
            try:
                reportes_link.first.click(timeout=5000, force=True)
            except Exception:
                pass
            page.wait_for_timeout(700)
        if not inventarios_ok:
            sidebar_root = self._sidebar_container(page)
            if self._click_sidebar_label(sidebar_root, "Ventas e inventarios", exact=False):
                inventarios_ok = True
                print("Clicked Ventas e inventarios (label fallback)")
        if not inventarios_ok:
            print("Could not click Ventas e inventarios")
            return False

        # Wait for report hub (main area often shows "Ventas e Inventarios")
        start = time.time()
        while (time.time() - start) * 1000 < 35000:
            try:
                if page.get_by_text(re.compile(r"Ventas\s+e\s+inventarios", re.I)).count() > 0:
                    break
                if "sells-and-inventories" in page.url.lower():
                    break
            except Exception:
                pass
            page.wait_for_timeout(400)

        # Step 3: "Ventas Diarias" — may open a new tab on another domain (SAP-style variable screen).
        report_page, diarias_ok = self._open_ventas_diarias_target(page, context)
        if not diarias_ok:
            print("Could not click Ventas Diarias")
            return False
        print("Clicked Ventas Diarias")

        # Final verification (variable entry screen or report shell)
        start = time.time()
        while (time.time() - start) * 1000 < 45000:
            try:
                if report_page.is_closed():
                    report_page = page
                url = report_page.url.lower()
                if "sells-and-inventories" in url:
                    print(f"Reached report area: {report_page.url}")
                    return True
                if "ventas" in url and "diarias" in url:
                    print(f"Reached daily sales URL: {report_page.url}")
                    return True
                if report_page.get_by_text(re.compile(r"Ventas\s+Diarias", re.I)).count() > 0:
                    print("Reached Ventas Diarias context (heading visible).")
                    return True
                if report_page.get_by_text(re.compile(r"Entrada\s+de\s+variables", re.I)).count() > 0:
                    print("Reached variable entry screen (Entrada de variables).")
                    return True
                if report_page.get_by_text("Variables generales", exact=False).count() > 0:
                    print("Reached Variables generales form.")
                    return True
            except Exception:
                pass
            page.wait_for_timeout(500)

        print("Did not confirm Ventas Diarias / variable screen after navigation")
        print(
            "If you only see an auth modal: use a persistent Chrome profile — set "
            "PLAYWRIGHT_USER_DATA_DIR in .env to a folder, run once, log in to Liverpool AND the "
            "report domain manually, then rerun the bot so SSO cookies are reused."
        )
        return False

    def download_report(self, page):
        page.wait_for_load_state("networkidle")

        page.click("text=Reportes")

        page.click("text=Ventas")

        with page.expect_download() as download_info:
            page.click("text=Descargar")

        download = download_info.value
        path = f"downloads/{download.suggested_filename}"
        download.save_as(path)

        print("Downloaded:", path)
