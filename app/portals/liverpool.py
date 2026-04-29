from playwright.sync_api import sync_playwright
import time
import os
import re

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
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()

            page.goto(self.url)
            self.wait_until_site_ready(page)
            self.login(page)
            self.handle_2fa(page)
            self.wait_until_home_ready(page)
            self.open_comercial_sidebar(page)
            print("Sidebar flow done. Keeping browser alive for 180 seconds...")
            page.wait_for_timeout(180000)
            # self.download_report(page)
    def wait_until_site_ready(self, page, max_retries=10):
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
                if "home" in url:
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
                # Home greeting card appears after successful auth.
                if "home" in page.url.lower() and page.locator("text=Buenas Noches").count() > 0:
                    print("Home page detected.")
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
            return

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
                        return
            except:
                pass
            page.wait_for_timeout(1000)

        print("Comercial was clicked, but sidebar was not detected. Keeping browser open.")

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